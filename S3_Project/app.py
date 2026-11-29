
from flask import Flask, jsonify, render_template, request, send_file
from pathlib import Path
from collections import Counter
import csv
import io
from datetime import datetime

# ---------------------------------------------------------
# APPLICATION CONFIGURATION
# ---------------------------------------------------------

app = Flask(__name__)

BASE = Path(__file__).resolve().parent
CSV_PATH = BASE / "data" / "synthetic_trades.csv"

ALLOWED_SYMBOLS = {
    "AAPL", "MSFT", "NVDA", "TSLA",
    "AMZN", "JPM", "META", "GOOGL"
}

ALLOWED_VENUES = {
    "NASDAQ", "NYSE", "IEX", "ARCA"
}

records = []
resolved_ids = set()


# ---------------------------------------------------------
# DATA LOADING
# ---------------------------------------------------------

def load_records():
    """
    Load synthetic trade records from the CSV file.

    Resets the demo resolution state whenever the CSV
    is reloaded.
    """
    global records, resolved_ids

    if not CSV_PATH.exists():
        raise FileNotFoundError(
            f"Could not find the synthetic trade file: {CSV_PATH}"
        )

    with CSV_PATH.open(
        newline="",
        encoding="utf-8"
    ) as file:
        reader = csv.DictReader(file)
        records = list(reader)

    resolved_ids = set()

    return len(records)


# ---------------------------------------------------------
# VALIDATION ENGINE
# ---------------------------------------------------------

def classify(row):
    """
    Evaluate an individual trade record against the
    configured validation rules.

    Returns a list of exception tuples:

    (
        exception_code,
        title,
        severity,
        explanation,
        recommended_action
    )
    """

    issues = []

    # 1. Missing execution timestamp
    timestamp = row.get("execution_timestamp", "").strip()

    if not timestamp:
        issues.append((
            "MISSING_TIMESTAMP",
            "Missing execution timestamp",
            "critical",
            (
                "The execution timestamp is blank. "
                "The record cannot be reliably sequenced "
                "for downstream reporting."
            ),
            (
                "Map the source field ExecTime to "
                "execution_timestamp, then reprocess "
                "the source row."
            )
        ))

    else:
        # 2. Invalid execution timestamp
        try:
            datetime.strptime(
                timestamp,
                "%Y-%m-%dT%H:%M:%SZ"
            )

        except ValueError:
            issues.append((
                "INVALID_TIMESTAMP",
                "Invalid timestamp format",
                "high",
                (
                    "The timestamp is not a valid UTC "
                    "ISO-8601 value. It may contain an "
                    "invalid time component."
                ),
                (
                    "Normalize the source timestamp to "
                    "UTC ISO-8601 and validate before release."
                )
            ))

    # 3. Unmapped security identifier
    symbol = row.get("symbol", "").strip()

    if symbol not in ALLOWED_SYMBOLS:
        issues.append((
            "UNMAPPED_SYMBOL",
            "Unmapped security identifier",
            "high",
            (
                f"The symbol {symbol} is not present in "
                "the configured security reference set."
            ),
            (
                "Review the client security master mapping "
                "and map the source identifier to a "
                "supported symbol."
            )
        ))

    # 4. Missing order identifier
    order_id = row.get("order_id", "").strip()

    if not order_id:
        issues.append((
            "MISSING_ORDER_ID",
            "Missing order identifier",
            "critical",
            (
                "No order identifier is present, preventing "
                "order-to-execution linkage."
            ),
            (
                "Restore the source order identifier from "
                "the originating order event."
            )
        ))

    # 5. Invalid execution quantity
    quantity = row.get("quantity", "").strip()

    try:
        numeric_quantity = float(quantity)

        if numeric_quantity <= 0:
            issues.append((
                "INVALID_QUANTITY",
                "Non-positive execution quantity",
                "high",
                "Execution quantity must be greater than zero.",
                (
                    "Confirm the source quantity sign "
                    "convention and correct the record upstream."
                )
            ))

    except (ValueError, TypeError):
        issues.append((
            "INVALID_QUANTITY",
            "Invalid execution quantity",
            "high",
            (
                "Execution quantity is missing or cannot "
                "be interpreted as a numeric value."
            ),
            (
                "Review the source quantity field and "
                "correct the value before reprocessing."
            )
        ))

    # 6. Unmapped execution venue
    venue = row.get("venue", "").strip()

    if venue not in ALLOWED_VENUES:
        issues.append((
            "UNMAPPED_VENUE",
            "Unmapped execution venue",
            "medium",
            (
                f"The venue {venue} is not mapped to a "
                "recognized MIC/venue alias."
            ),
            (
                "Add the client venue alias to the venue "
                "mapping table, then rerun validation."
            )
        ))

    return issues


# ---------------------------------------------------------
# RECORD ENRICHMENT AND EXCEPTION GENERATION
# ---------------------------------------------------------

def build_payload():
    """
    Run the validation engine against every record.

    Converts validation tuples into dictionaries so the
    JavaScript frontend can access properties such as:

        issue.title
        issue.severity
        issue.code
        issue.explanation
        issue.recommendation
        issue.resolved
    """

    enriched = []

    # Identify duplicate order identifiers.
    order_counts = Counter(
        row.get("order_id", "").strip()
        for row in records
        if row.get("order_id", "").strip()
    )

    for row in records:

        # Run the standard validation rules.
        issues = classify(row)

        # 7. Duplicate order identifier
        order_id = row.get("order_id", "").strip()

        if order_id and order_counts[order_id] > 1:
            issues.append((
                "DUPLICATE_ORDER",
                "Duplicate order identifier",
                "medium",
                (
                    "This order identifier appears on more "
                    "than one execution record."
                ),
                (
                    "Confirm whether this is a legitimate "
                    "multi-fill relationship or a duplicate "
                    "source event."
                )
            ))

        record_id = row["record_id"]

        # Convert tuples into frontend-compatible objects.
        issue_objects = []

        for issue in issues:

            code = issue[0]

            issue_id = f"{record_id}:{code}"

            is_resolved = issue_id in resolved_ids

            issue_objects.append({
                "code": code,
                "title": issue[1],
                "severity": issue[2],
                "explanation": issue[3],
                "recommendation": issue[4],
                "resolved": is_resolved
            })

        # Keep unresolved issues separate from all issues.
        active_issues = [
            issue
            for issue in issue_objects
            if not issue["resolved"]
        ]

        # Determine the record's current status.
        if issue_objects and not active_issues:
            status = "RESOLVED"

        elif active_issues:
            status = "EXCEPTION"

        else:
            status = "CLEAN"

        enriched.append({
            **row,
            "issues": issue_objects,
            "active_issues": active_issues,
            "status": status
        })

    return enriched


# ---------------------------------------------------------
# MAIN DASHBOARD
# ---------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


# ---------------------------------------------------------
# API: DASHBOARD DATA
# ---------------------------------------------------------

@app.route("/api/data")
def api_data():

    enriched = build_payload()

    # Collect every currently unresolved exception.
    active_issues = [
        issue
        for row in enriched
        for issue in row["active_issues"]
    ]

    # Count exceptions by severity.
    severity_counts = Counter(
        issue["severity"]
        for issue in active_issues
    )

    # Count exceptions by description.
    issue_type_counts = Counter(
        issue["title"]
        for issue in active_issues
    )

    # Count records with no active exceptions.
    clean_records = sum(
        1
        for row in enriched
        if not row["active_issues"]
    )

    total_records = len(enriched)

    impacted_records = total_records - clean_records

    # Calculate data quality percentage.
    quality_score = (
        round(clean_records / total_records * 100, 1)
        if total_records
        else 0
    )

    return jsonify({

        "records": enriched,

        "summary": {
            "total": total_records,
            "clean": clean_records,
            "exceptions": impacted_records,
            "exception_count": len(active_issues),
            "quality": quality_score,
            "critical": severity_counts["critical"],
            "high": severity_counts["high"],
            "medium": severity_counts["medium"]
        },

        "issue_types": [
            {
                "name": name,
                "count": count
            }
            for name, count in issue_type_counts.most_common()
        ],

        "clients": sorted(
            set(row["client"] for row in enriched)
        ),

        "resolved_count": len(resolved_ids)

    })


# ---------------------------------------------------------
# API: RESOLVE AN EXCEPTION
# ---------------------------------------------------------

@app.post("/api/resolve")
def resolve():

    data = request.get_json(silent=True) or {}

    record_id = data.get("record_id")
    code = data.get("code")

    if not record_id or not code:
        return jsonify({
            "error": "record_id and code are required"
        }), 400

    match = next(
        (
            row for row in records
            if row["record_id"] == record_id
        ),
        None
    )

    if not match:
        return jsonify({
            "error": "Record not found"
        }), 404

    # Confirm that the requested exception actually exists.
    existing_codes = {
        issue[0]
        for issue in classify(match)
    }

    order_counts = Counter(
        row.get("order_id", "").strip()
        for row in records
        if row.get("order_id", "").strip()
    )

    if (
        code == "DUPLICATE_ORDER"
        and match.get("order_id", "").strip()
        and order_counts[match["order_id"].strip()] > 1
    ):
        existing_codes.add("DUPLICATE_ORDER")

    if code not in existing_codes:
        return jsonify({
            "error": "Exception does not exist for this record"
        }), 400

    # Prototype only: this is an in-memory resolution.
    # The original CSV is never modified.
    resolved_ids.add(f"{record_id}:{code}")

    return jsonify({
        "ok": True,
        "message": "Resolution recorded in prototype audit trail."
    })


# ---------------------------------------------------------
# API: RESET DEMO RESOLUTIONS
# ---------------------------------------------------------

@app.post("/api/reset")
def reset():

    resolved_ids.clear()

    return jsonify({
        "ok": True,
        "message": "Demo resolution state has been reset."
    })


# ---------------------------------------------------------
# API: INVESTIGATION ASSISTANT
# ---------------------------------------------------------

@app.post("/api/assistant")
def assistant():

    data = request.get_json(silent=True) or {}

    prompt = (
        data.get("prompt") or ""
    ).lower()

    payload = build_payload()

    active_rows = [
        row
        for row in payload
        if row["active_issues"]
    ]

    # ---------------------------------------------
    # Timestamp investigation
    # ---------------------------------------------

    if "timestamp" in prompt or "time" in prompt:

        matching = [
            row
            for row in active_rows
            if any(
                issue["code"] in (
                    "MISSING_TIMESTAMP",
                    "INVALID_TIMESTAMP"
                )
                for issue in row["active_issues"]
            )
        ]

        answer = (
            f"I found {len(matching)} records with timestamp "
            "defects. The highest-value first check is the "
            "client export mapping: compare the source ExecTime "
            "field with the configured execution_timestamp "
            "target. Validate timezone and format before "
            "replaying affected rows."
        )

        sql = (
            "SELECT record_id, client, execution_timestamp\n"
            "FROM synthetic_trades\n"
            "WHERE execution_timestamp IS NULL\n"
            "   OR execution_timestamp !~ '^\\\\d{4}-\\\\d{2}-\\\\d{2}T';"
        )

    # ---------------------------------------------
    # Duplicate order investigation
    # ---------------------------------------------

    elif "duplicate" in prompt or "order" in prompt:

        matching = [
            row
            for row in active_rows
            if any(
                issue["code"] == "DUPLICATE_ORDER"
                for issue in row["active_issues"]
            )
        ]

        answer = (
            f"I found {len(matching)} records currently flagged "
            "for duplicate order identifiers. Do not auto-delete: "
            "multiple executions can legitimately share an order. "
            "Compare execution_id and source event lineage, then "
            "classify true duplicate events separately from valid "
            "multi-fills."
        )

        sql = (
            "SELECT order_id, COUNT(*) AS execution_rows\n"
            "FROM synthetic_trades\n"
            "GROUP BY order_id\n"
            "HAVING COUNT(*) > 1\n"
            "ORDER BY execution_rows DESC;"
        )

    # ---------------------------------------------
    # Venue investigation
    # ---------------------------------------------

    elif "venue" in prompt:

        matching = [
            row
            for row in active_rows
            if any(
                issue["code"] == "UNMAPPED_VENUE"
                for issue in row["active_issues"]
            )
        ]

        answer = (
            f"There are {len(matching)} records with unmapped "
            "venues. This looks like a client-specific "
            "reference-data gap rather than a trade-value issue. "
            "Confirm the venue alias with the client, add an "
            "approved mapping, and rerun validation."
        )

        sql = (
            "SELECT venue, COUNT(*) AS affected_rows\n"
            "FROM synthetic_trades\n"
            "GROUP BY venue\n"
            "ORDER BY affected_rows DESC;"
        )

    # ---------------------------------------------
    # Client investigation
    # ---------------------------------------------

    elif "client" in prompt or "apex" in prompt:

        answer = (
            "For a client health review, I would lead with data "
            "quality, delivery timeliness, and open critical "
            "exceptions. The current sample contains three "
            "fictional clients. Filter to one client, review its "
            "exception mix, and export the exception register "
            "for a client-ready follow-up."
        )

        sql = (
            "SELECT client, COUNT(*) AS records,\n"
            "       SUM(CASE WHEN execution_timestamp IS NULL "
            "THEN 1 ELSE 0 END) AS missing_timestamps\n"
            "FROM synthetic_trades\n"
            "GROUP BY client;"
        )

    # ---------------------------------------------
    # General investigation
    # ---------------------------------------------

    else:

        answer = (
            f"The current file contains {len(records)} synthetic "
            "trade records. I would triage critical timestamp "
            "and linkage issues first, then high-severity "
            "identifier and quantity defects, followed by "
            "medium-severity reference-data exceptions. "
            "Every proposed fix should be reviewed and recorded "
            "before reprocessing."
        )

        sql = (
            "SELECT * FROM synthetic_trades\n"
            "WHERE execution_timestamp IS NULL\n"
            "   OR symbol NOT IN "
            "('AAPL','MSFT','NVDA','TSLA','AMZN','JPM','META','GOOGL');"
        )

    return jsonify({
        "answer": answer,
        "sql": sql,
        "confidence": "Rule-backed guidance • synthetic dataset"
    })


# ---------------------------------------------------------
# API: EXPORT EXCEPTION REGISTER
# ---------------------------------------------------------

@app.get("/api/export")
def export():

    enriched = build_payload()

    output = io.StringIO()

    fields = [
        "record_id",
        "client",
        "order_id",
        "execution_id",
        "symbol",
        "side",
        "quantity",
        "price",
        "venue",
        "execution_timestamp",
        "status",
        "active_exception_count"
    ]

    writer = csv.DictWriter(
        output,
        fieldnames=fields
    )

    writer.writeheader()

    for row in enriched:

        export_row = {
            key: row.get(key, "")
            for key in fields
            if key not in (
                "status",
                "active_exception_count"
            )
        }

        export_row["status"] = row["status"]

        export_row["active_exception_count"] = len(
            row["active_issues"]
        )

        writer.writerow(export_row)

    memory_file = io.BytesIO(
        output.getvalue().encode("utf-8")
    )

    memory_file.seek(0)

    return send_file(
        memory_file,
        mimetype="text/csv",
        as_attachment=True,
        download_name="clientops_exception_register.csv"
    )


# ---------------------------------------------------------
# API: RELOAD SOURCE CSV
# ---------------------------------------------------------

@app.post("/api/reload")
def reload_data():

    try:
        count = load_records()

        return jsonify({
            "ok": True,
            "records_loaded": count,
            "message": "Synthetic CSV reloaded successfully."
        })

    except FileNotFoundError as error:

        return jsonify({
            "ok": False,
            "error": str(error)
        }), 500


# ---------------------------------------------------------
# APPLICATION STARTUP
# ---------------------------------------------------------

if __name__ == "__main__":

    try:
        loaded_count = load_records()

        print("------------------------------------------")
        print("S3 ClientOps Intelligence")
        print("------------------------------------------")
        print(f"Loaded {loaded_count} synthetic trade records.")
        print(f"CSV source: {CSV_PATH}")
        print("Starting Flask development server...")
        print("Open http://127.0.0.1:5000 in your browser.")
        print("------------------------------------------")

        app.run(
            debug=True,
            port=5000
        )

    except FileNotFoundError as error:

        print(f"STARTUP ERROR: {error}")

else:
    # Support WSGI servers that import this module.
    load_records()
