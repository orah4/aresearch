import os
import io
import csv
import json
import datetime

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    session,
    url_for,
    flash,
    send_from_directory,
    Response,
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename


# -------------------------------------------------
# Basic Flask setup
# -------------------------------------------------
app = Flask(__name__)
app.secret_key = "afri_knowledge_hub_secret_key"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Static / upload folders
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

# JSON files
USERS_FILE = os.path.join(BASE_DIR, "users.json")
PAPERS_FILE = os.path.join(BASE_DIR, "papers.json")


# -------------------------------------------------
# Helper functions for JSON storage
# -------------------------------------------------
def read_json(path):
    """Safely read JSON or return empty list if missing / bad."""
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def write_json(path, data):
    """Write JSON with pretty formatting."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)


def ensure_default_admin():
    """
    Ensure there is at least one admin account.
    Default admin:
      email: admin@afrihub.com
      password: admin123
    """
    users = read_json(USERS_FILE)
    has_admin = any(u.get("role") == "admin" for u in users)

    if not has_admin:
        default_admin = {
            "fullname": "System Administrator",
            "email": "admin@afrihub.com",
            "password": generate_password_hash("admin123"),
            "role": "admin",
        }
        users.append(default_admin)
        write_json(USERS_FILE, users)


def init_system():
    """Create JSON files & default admin on first run."""
    if not os.path.exists(USERS_FILE):
        write_json(USERS_FILE, [])
    if not os.path.exists(PAPERS_FILE):
        write_json(PAPERS_FILE, [])
    ensure_default_admin()


# Run initialization immediately (Flask 3 compatible)
init_system()


# -------------------------------------------------
# Small helpers
# -------------------------------------------------
def login_required(role=None):
    """
    Simple helper to check login and (optionally) role.

    Usage in routes:
        if not login_required(): return redirect(url_for("login"))
        if not login_required("admin"): return redirect(url_for("login"))
    """
    if "email" not in session:
        return False
    if role and session.get("role") != role:
        return False
    return True


def filter_papers_for_analytics(papers, year=None, author=None, journal=None):
    """Apply optional filters for analytics & export."""
    year = (year or "").strip()
    author = (author or "").strip().lower()
    journal = (journal or "").strip().lower()

    def matches(p):
        if year and p.get("year", "") != year:
            return False
        if author and author not in p.get("author", "").lower():
            return False
        if journal and journal not in p.get("journal", "").lower():
            return False
        return True

    return [p for p in papers if matches(p)]


def get_filtered_papers_from_request():
    """Helper to reuse same filtering in analytics + exports."""
    papers = read_json(PAPERS_FILE)
    year = request.args.get("year", "").strip()
    author = request.args.get("author", "").strip()
    journal = request.args.get("journal", "").strip()
    return filter_papers_for_analytics(papers, year, author, journal)


# -------------------------------------------------
# PUBLIC LANDING + SEARCH
# -------------------------------------------------
@app.route("/")
def home():
    """
    Public landing page.

    - Shows search bar and list of papers (title, author, year, journal).
    - NO login required to view/search.
    - Download still requires login (via /download/<filename>).
    """
    papers = read_json(PAPERS_FILE)

    # Filters
    q = request.args.get("q", "").strip().lower()
    year_filter = request.args.get("year", "").strip()
    journal_filter = request.args.get("journal", "").strip()

    filtered = []
    for p in papers:
        if year_filter and p.get("year") != year_filter:
            continue
        if journal_filter and journal_filter.lower() not in p.get("journal", "").lower():
            continue
        if q:
            haystack = " ".join(
                [
                    p.get("title", ""),
                    p.get("author", ""),
                    p.get("journal", ""),
                    p.get("year", ""),
                ]
            ).lower()
            if q not in haystack:
                continue
        filtered.append(p)

    # Sort newest first
    filtered = sorted(
        filtered,
        key=lambda x: x.get("uploaded_at", ""),
        reverse=True,
    )

    # Options for filters
    years = sorted({p.get("year") for p in papers if p.get("year")})
    journals = sorted({p.get("journal") for p in papers if p.get("journal")})

    # Info about logged-in user (optional)
    current_user = None
    if "email" in session:
        current_user = {
            "fullname": session.get("fullname"),
            "role": session.get("role"),
            "email": session.get("email"),
        }

    return render_template(
        "home.html",          # <-- design this as your landing page
        user=current_user,
        papers=filtered,
        q=q,
        year_filter=year_filter,
        journal_filter=journal_filter,
        years=years,
        journals=journals,
    )


# -------------------------------------------------
# Authentication routes
# -------------------------------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        fullname = request.form.get("fullname", "").strip()
        email = request.form.get("email", "").strip().lower()
        password_raw = request.form.get("password", "").strip()

        if not fullname or not email or not password_raw:
            flash("All fields are required.", "danger")
            return redirect(url_for("register"))

        users = read_json(USERS_FILE)

        # Check if email already exists
        if any(u.get("email") == email for u in users):
            flash("Email already exists. Please login.", "warning")
            return redirect(url_for("login"))

        user = {
            "fullname": fullname,
            "email": email,
            "password": generate_password_hash(password_raw),
            "role": "user",
        }
        users.append(user)
        write_json(USERS_FILE, users)

        flash("Registration successful. You can now login.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password_raw = request.form.get("password", "").strip()

        users = read_json(USERS_FILE)
        for u in users:
            if u.get("email") == email and check_password_hash(
                u.get("password"), password_raw
            ):
                session["email"] = u.get("email")
                session["fullname"] = u.get("fullname")
                session["role"] = u.get("role")

                flash("Login successful.", "success")

                # Redirect according to role
                if u.get("role") == "admin":
                    return redirect(url_for("admin_dashboard"))
                return redirect(url_for("user_dashboard"))

        flash("Invalid email or password.", "danger")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    # Clean logout, no flash to avoid confusion
    return redirect(url_for("login"))


# -------------------------------------------------
# User routes
# -------------------------------------------------
@app.route("/user/dashboard")
def user_dashboard():
    if not login_required():
        return redirect(url_for("login"))

    papers = read_json(PAPERS_FILE)
    my_papers = [p for p in papers if p.get("uploaded_by") == session.get("email")]

    total_papers = len(my_papers)
    total_downloads = sum(p.get("downloads", 0) for p in my_papers)
    total_citations = sum(p.get("citations", 0) for p in my_papers)

    stats = {
        "total_papers": total_papers,
        "total_downloads": total_downloads,
        "total_citations": total_citations,
    }

    return render_template(
        "user_dashboard.html",
        name=session.get("fullname"),
        stats=stats,
    )


@app.route("/user/papers")
def user_papers():
    """My Papers page – with filters, search, pagination."""
    if not login_required():
        return redirect(url_for("login"))

    user = {
        "fullname": session.get("fullname"),
        "email": session.get("email"),
    }

    email = session.get("email")
    all_papers = [p for p in read_json(PAPERS_FILE) if p.get("uploaded_by") == email]

    # Filters
    q = request.args.get("q", "").strip().lower()
    year_filter = request.args.get("year", "").strip()
    journal_filter = request.args.get("journal", "").strip()

    filtered = []
    for p in all_papers:
        if year_filter and p.get("year") != year_filter:
            continue
        if journal_filter and p.get("journal") != journal_filter:
            continue
        if q:
            haystack = " ".join(
                [
                    p.get("title", ""),
                    p.get("author", ""),
                    p.get("journal", ""),
                    p.get("year", ""),
                ]
            ).lower()
            if q not in haystack:
                continue
        filtered.append(p)

    filtered = sorted(
        filtered,
        key=lambda x: x.get("uploaded_at", ""),
        reverse=True,
    )

    # Pagination
    total_results = len(filtered)
    per_page = 10
    try:
        page = int(request.args.get("page", 1))
    except ValueError:
        page = 1
    page = max(page, 1)

    start = (page - 1) * per_page
    end = start + per_page
    page_items = filtered[start:end]

    total_pages = max((total_results + per_page - 1) // per_page, 1)

    years = sorted({p.get("year") for p in all_papers if p.get("year")})
    journals = sorted({p.get("journal") for p in all_papers if p.get("journal")})

    return render_template(
        "user_papers.html",
        user=user,
        papers=page_items,
        total_results=total_results,
        page=page,
        total_pages=total_pages,
        q=q,
        year_filter=year_filter,
        journal_filter=journal_filter,
        years=years,
        journals=journals,
    )


@app.route("/user/profile", methods=["GET", "POST"])
def user_profile():
    if not login_required():
        return redirect(url_for("login"))

    email = session.get("email")
    users = read_json(USERS_FILE)
    user = next((u for u in users if u.get("email") == email), None)

    if not user:
        flash("User account not found.", "danger")
        return redirect(url_for("logout"))

    # Ensure extended fields exist
    user.setdefault("institution", "")
    user.setdefault("department", "")
    user.setdefault("bio", "")

    if request.method == "POST":
        fullname = request.form.get("fullname", "").strip() or user.get("fullname", "")
        new_email = request.form.get("email", "").strip().lower() or email
        institution = request.form.get("institution", "").strip()
        department = request.form.get("department", "").strip()
        bio = request.form.get("bio", "").strip()
        new_password = request.form.get("password", "").strip()

        # Check duplicate email
        if new_email != email and any(
            u.get("email") == new_email for u in users if u is not user
        ):
            flash("This email is already in use by another account.", "warning")
        else:
            user["fullname"] = fullname
            user["email"] = new_email
            user["institution"] = institution
            user["department"] = department
            user["bio"] = bio

            if new_password:
                user["password"] = generate_password_hash(new_password)

            session["email"] = new_email
            session["fullname"] = fullname

            write_json(USERS_FILE, users)
            flash("Profile updated successfully.", "success")
            return redirect(url_for("user_profile"))

    return render_template("user_profile.html", user=user)


@app.route("/user/upload", methods=["GET", "POST"])
def upload_paper():
    if not login_required():
        return redirect(url_for("login"))

    if request.method == "POST":
        author_name = request.form.get("author_name", "").strip()
        title = request.form.get("title", "").strip()
        journal = request.form.get("journal", "").strip()
        year = request.form.get("year", "").strip()
        pdf = request.files.get("pdf")

        if not author_name or not title or not journal or not year or not pdf:
            flash("All fields are required, including the PDF file.", "danger")
            return redirect(url_for("upload_paper"))

        filename = secure_filename(pdf.filename)
        if not filename:
            flash("Invalid file name.", "danger")
            return redirect(url_for("upload_paper"))

        save_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
        pdf.save(save_path)

        papers = read_json(PAPERS_FILE)
        papers.append(
            {
                "author": author_name,
                "title": title,
                "journal": journal,
                "year": year,
                "uploaded_by": session.get("email"),
                "file": filename,
                "uploaded_at": datetime.datetime.now().strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
                "downloads": 0,
                "citations": 0,
            }
        )
        write_json(PAPERS_FILE, papers)

        flash("Paper uploaded successfully.", "success")
        return redirect(url_for("user_papers"))

    return render_template("upload_paper.html")


@app.route("/download/<filename>")
def download_file(filename):
    """
    Download is ONLY for logged-in users.
    Public home can show papers, but this route enforces login.
    """
    if not login_required():
        flash("Please login or register to download papers.", "warning")
        return redirect(url_for("login"))

    papers = read_json(PAPERS_FILE)
    changed = False

    for p in papers:
        if p.get("file") == filename:
            p["downloads"] = p.get("downloads", 0) + 1
            changed = True
            break

    if changed:
        write_json(PAPERS_FILE, papers)

    return send_from_directory(app.config["UPLOAD_FOLDER"], filename, as_attachment=True)


@app.route("/user/analytics")
def user_analytics():
    if not login_required():
        return redirect(url_for("login"))

    email = session.get("email")
    papers = [p for p in read_json(PAPERS_FILE) if p.get("uploaded_by") == email]

    total_papers = len(papers)
    total_downloads = sum(p.get("downloads", 0) for p in papers)
    total_citations = sum(p.get("citations", 0) for p in papers)

    # Group by year
    per_year = {}
    for p in papers:
        y = p.get("year", "Unknown")
        per_year[y] = per_year.get(y, 0) + 1

    # Group by journal
    per_journal = {}
    for p in papers:
        j = p.get("journal", "Unknown")
        per_journal[j] = per_journal.get(j, 0) + 1

    year_labels = list(per_year.keys())
    year_values = list(per_year.values())
    journal_labels = list(per_journal.keys())
    journal_values = list(per_journal.values())

    return render_template(
        "user_analytics.html",
        total_papers=total_papers,
        total_downloads=total_downloads,
        total_citations=total_citations,
        year_labels=year_labels,
        year_values=year_values,
        journal_labels=journal_labels,
        journal_values=journal_values,
    )


# -------------------------------------------------
# Admin routes
# -------------------------------------------------
@app.route("/admin/dashboard")
def admin_dashboard():
    if not login_required("admin"):
        return redirect(url_for("login"))

    papers = read_json(PAPERS_FILE)

    # Count submissions per author
    author_stats = {}
    for p in papers:
        author = p.get("author", "Unknown")
        author_stats[author] = author_stats.get(author, 0) + 1

    total_papers = len(papers)
    total_authors = len(author_stats)

    return render_template(
        "admin_dashboard.html",
        stats=author_stats,
        total_papers=total_papers,
        total_authors=total_authors,
    )


@app.route("/admin/view-papers")
def view_papers():
    if not login_required("admin"):
        return redirect(url_for("login"))

    papers = read_json(PAPERS_FILE)
    papers_sorted = sorted(
        papers, key=lambda x: x.get("uploaded_at", ""), reverse=True
    )
    return render_template("view_papers.html", papers=papers_sorted)


@app.route("/admin/analytics")
def analytics():
    if not login_required("admin"):
        return redirect(url_for("login"))

    papers = read_json(PAPERS_FILE)

    # Dropdown data
    available_years = sorted({p.get("year") for p in papers if p.get("year")})
    available_authors = sorted({p.get("author") for p in papers if p.get("author")})
    available_journals = sorted({p.get("journal") for p in papers if p.get("journal")})

    year_filter = request.args.get("year", "").strip()
    author_filter = request.args.get("author", "").strip()
    journal_filter = request.args.get("journal", "").strip()

    filtered = filter_papers_for_analytics(
        papers, year_filter, author_filter, journal_filter
    )

    # Year stats
    year_stats = {}
    for p in filtered:
        year = p.get("year", "Unknown")
        year_stats[year] = year_stats.get(year, 0) + 1

    # Journal stats
    journal_stats = {}
    for p in filtered:
        journal = p.get("journal", "Unknown")
        journal_stats[journal] = journal_stats.get(journal, 0) + 1

    year_labels = sorted(year_stats.keys())
    year_values = [year_stats[y] for y in year_labels]

    journal_labels = sorted(journal_stats.keys())
    journal_values = [journal_stats[j] for j in journal_labels]

    # Timeline: same as year stats for now
    timeline_labels = year_labels
    timeline_values = year_values

    summary = {
        "total_papers": len(filtered),
        "total_years": len(year_stats),
        "total_journals": len(journal_stats),
        "total_authors": len(
            {p.get("author", "") for p in filtered if p.get("author")}
        ),
    }

    return render_template(
        "analytics.html",
        year_filter=year_filter,
        author_filter=author_filter,
        journal_filter=journal_filter,
        years=available_years,
        authors=available_authors,
        journals=available_journals,
        year_stats=year_stats,
        journal_stats=journal_stats,
        year_labels=year_labels,
        year_values=year_values,
        journal_labels=journal_labels,
        journal_values=journal_values,
        timeline_labels=timeline_labels,
        timeline_values=timeline_values,
        summary=summary,
    )


@app.route("/admin/analytics/export/csv")
def analytics_export_csv():
    if not login_required("admin"):
        return redirect(url_for("login"))

    filtered = get_filtered_papers_from_request()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        ["Author", "Title", "Journal", "Year", "Uploaded By", "Uploaded At"]
    )
    for p in filtered:
        writer.writerow(
            [
                p.get("author", ""),
                p.get("title", ""),
                p.get("journal", ""),
                p.get("year", ""),
                p.get("uploaded_by", ""),
                p.get("uploaded_at", ""),
            ]
        )

    csv_data = output.getvalue()
    output.close()
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=afri_analytics.csv"},
    )


@app.route("/admin/analytics/export/excel")
def analytics_export_excel():
    if not login_required("admin"):
        return redirect(url_for("login"))

    filtered = get_filtered_papers_from_request()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        ["Author", "Title", "Journal", "Year", "Uploaded By", "Uploaded At"]
    )
    for p in filtered:
        writer.writerow(
            [
                p.get("author", ""),
                p.get("title", ""),
                p.get("journal", ""),
                p.get("year", ""),
                p.get("uploaded_by", ""),
                p.get("uploaded_at", ""),
            ]
        )

    data = output.getvalue()
    output.close()
    return Response(
        data,
        mimetype="application/vnd.ms-excel",
        headers={"Content-Disposition": "attachment; filename=afri_analytics.xls"},
    )


@app.route("/admin/analytics/export/pdf")
def analytics_export_pdf():
    if not login_required("admin"):
        return redirect(url_for("login"))

    filtered = get_filtered_papers_from_request()

    lines = [
        "Afri Knowledge Hub - Analytics Report",
        "------------------------------------",
        f"Total records: {len(filtered)} generated at {datetime.datetime.now()}",
        "",
    ]

    for p in filtered:
        lines.append(
            f"{p.get('year','')} - {p.get('author','')} - "
            f"{p.get('title','')} ({p.get('journal','')})"
        )

    report_text = "\n".join(lines)

    return Response(
        report_text,
        mimetype="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename=afri_analytics_report.pdf"
        },
    )


@app.route("/admin/search")
def admin_search():
    if not login_required("admin"):
        return redirect(url_for("login"))

    query = request.args.get("q", "").lower().strip()
    papers = read_json(PAPERS_FILE)

    results = []
    if query:
        for p in papers:
            if (
                query in p.get("author", "").lower()
                or query in p.get("title", "").lower()
                or query in p.get("year", "").lower()
                or query in p.get("journal", "").lower()
                or query in p.get("conference", "").lower()
                or query in p.get("publisher", "").lower()
                or query in p.get("vendor", "").lower()
                or query in p.get("keywords", "").lower()
            ):
                results.append(p)

    return render_template("admin_search.html", results=results, query=query)


@app.route("/admin/analytics-data")
def analytics_data():
    if not login_required("admin"):
        return redirect(url_for("login"))

    papers = get_filtered_papers_from_request()

    year_stats = {}
    journal_stats = {}
    timeline_stats = {}

    for p in papers:
        y = p.get("year", "Unknown")
        year_stats[y] = year_stats.get(y, 0) + 1

        j = p.get("journal", "Unknown")
        journal_stats[j] = journal_stats.get(j, 0) + 1

        # Timeline currently grouped by year
        timeline_stats[y] = timeline_stats.get(y, 0) + 1

    summary = {
        "total_papers": len(papers),
        "total_years": len(year_stats),
        "total_journals": len(journal_stats),
    }

    return {
        "summary": summary,
        "year_stats": year_stats,
        "journal_stats": journal_stats,
        "timeline_stats": timeline_stats,
    }


# -------------------------------------------------
# Run app
# -------------------------------------------------
if __name__ == "__main__":
    app.run(debug=True)
