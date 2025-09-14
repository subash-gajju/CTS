from __future__ import annotations
import os
import csv
import sqlite3
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime
from typing import List, Tuple, Optional

# --------------------------- Path-safe DB location ----------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(BASE_DIR, "training.db")


# ------------------------------ Small utilities -------------------------------

def now_iso() -> str:
    """Current local timestamp in ISO format (seconds precision)."""
    return datetime.now().replace(microsecond=0).isoformat()

def norm(s: str) -> str:
    """Normalize for case-insensitive, whitespace-insensitive comparisons."""
    return " ".join(s.strip().lower().split())


# ----------------------------- Database bootstrap -----------------------------

def connect_db() -> sqlite3.Connection:
    """Create a connection with foreign keys enabled."""
    conn = sqlite3.connect(DB_FILE)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def init_db() -> None:
    """Create tables if missing and seed the admin account."""
    conn = connect_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS modules(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            length TEXT NOT NULL,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS enrolments(
            user_id INTEGER NOT NULL,
            module_id INTEGER NOT NULL,
            status TEXT NOT NULL CHECK(status IN('pending','completed')),
            completed_at TEXT,
            PRIMARY KEY(user_id, module_id),
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(module_id) REFERENCES modules(id) ON DELETE CASCADE
        );
    """)

    # Seed admin (lowercase username per normalization rule)
    cur.execute("SELECT id FROM users WHERE username=?", ("admin",))
    if not cur.fetchone():
        cur.execute(
            "INSERT INTO users (username, password, is_admin) VALUES (?, ?, 1)",
            ("admin", "secret")
        )
        admin_id = cur.lastrowid
        # Enrol admin to existing modules as pending
        cur.execute("SELECT id FROM modules")
        for (mid,) in cur.fetchall():
            cur.execute(
                "INSERT OR IGNORE INTO enrolments (user_id, module_id, status, completed_at) VALUES (?, ?, 'pending', NULL)",
                (admin_id, mid)
            )

    conn.commit()
    conn.close()


# ------------------------------ Data Access Layer -----------------------------

def register_user(username: str, password: str) -> Tuple[bool, str]:
    """Create a new non-admin user; enroll them in all existing modules as pending."""
    u = norm(username)
    p = password.strip()
    if not u or not p:
        return False, "Username and password are required."

    conn = connect_db()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO users (username, password, is_admin) VALUES (?, ?, 0)",
            (u, p)
        )
        uid = cur.lastrowid
        # Enrol into all existing modules as pending
        cur.execute("SELECT id FROM modules")
        for (mid,) in cur.fetchall():
            cur.execute(
                "INSERT OR IGNORE INTO enrolments (user_id, module_id, status, completed_at) VALUES (?, ?, 'pending', NULL)",
                (uid, mid)
            )
        conn.commit()
        return True, "Account created. You can log in now."
    except sqlite3.IntegrityError:
        return False, "That username is already taken."
    finally:
        conn.close()

def authenticate(username: str, password: str) -> Optional[Tuple[int, bool]]:
    """Return (user_id, is_admin) if credentials are valid; else None."""
    u = norm(username)
    p = password.strip()
    conn = connect_db()
    cur = conn.cursor()
    cur.execute("SELECT id, is_admin FROM users WHERE username=? AND password=?", (u, p))
    row = cur.fetchone()
    conn.close()
    return (row[0], bool(row[1])) if row else None

def add_module(title: str, length: str, question: str, answer: str) -> Tuple[bool, str]:
    """Create a training module and enroll all existing users as pending."""
    t = title.strip()
    l = length.strip()
    q = question.strip()
    a = answer.strip()
    if not (t and l and q and a):
        return False, "All fields are required."

    conn = connect_db()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO modules (title, length, question, answer, created_at) VALUES (?, ?, ?, ?, ?)",
            (t, l, q, a, now_iso())
        )
        mid = cur.lastrowid
        # Enrol every user as pending
        cur.execute("SELECT id FROM users")
        for (uid,) in cur.fetchall():
            cur.execute(
                "INSERT OR IGNORE INTO enrolments (user_id, module_id, status, completed_at) VALUES (?, ?, 'pending', NULL)",
                (uid, mid)
            )
        conn.commit()
        return True, f"Module added (ID {mid})."
    except Exception as e:
        return False, f"Failed to add module: {e}"
    finally:
        conn.close()

def list_users() -> List[Tuple[int, str, int]]:
    """Return (id, username, is_admin) ordered by username (admin will appear naturally first as 'admin')."""
    conn = connect_db()
    cur = conn.cursor()
    cur.execute("SELECT id, username, is_admin FROM users ORDER BY username ASC;")
    rows = cur.fetchall()
    conn.close()
    return rows

def list_pending(user_id: int) -> List[Tuple[int, str, str, str, str, str]]:
    """
    Pending modules for a user ordered by module.created_at asc.
    Returns tuples: (mid, title, length, question, answer, created_at)
    """
    conn = connect_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT m.id, m.title, m.length, m.question, m.answer, m.created_at
        FROM enrolments e
        JOIN modules m ON m.id = e.module_id
        WHERE e.user_id = ? AND e.status = 'pending'
        ORDER BY m.created_at ASC;
    """, (user_id,))
    rows = cur.fetchall()
    conn.close()
    return rows

def list_completed(user_id: int) -> List[Tuple[int, str, str, str]]:
    """
    Completed modules for a user ordered by enrolments.completed_at asc.
    Returns tuples: (mid, title, length, completed_at)
    """
    conn = connect_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT m.id, m.title, m.length, e.completed_at
        FROM enrolments e
        JOIN modules m ON m.id = e.module_id
        WHERE e.user_id = ? AND e.status = 'completed'
        ORDER BY e.completed_at ASC;
    """, (user_id,))
    rows = cur.fetchall()
    conn.close()
    return rows

def mark_completed(user_id: int, module_id: int) -> bool:
    """Mark the (user, module) as completed if currently pending."""
    conn = connect_db()
    cur = conn.cursor()
    cur.execute("""
        UPDATE enrolments
        SET status='completed', completed_at=?
        WHERE user_id=? AND module_id=? AND status='pending';
    """, (now_iso(), user_id, module_id))
    changed = cur.rowcount > 0
    conn.commit()
    conn.close()
    return changed

def export_rows_to_csv(path: str, headers: List[str], rows: List[Tuple]) -> None:
    """Export a 2D list/rows to CSV with UTF-8 encoding."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        for r in rows:
            writer.writerow(r)


# ------------------------------------ GUI ------------------------------------

def info(msg: str) -> None:
    messagebox.showinfo("Info", msg)

def warn(msg: str) -> None:
    messagebox.showwarning("Notice", msg)

def err(msg: str) -> None:
    messagebox.showerror("Error", msg)


class App(tk.Tk):
    """Root window that swaps between Login, Admin, and User views."""
    def __init__(self) -> None:
        super().__init__()
        self.title("Cyber Security Training System")
        self.geometry("760x540")
        self.minsize(720, 520)

        self.user_id: Optional[int] = None
        self.username: Optional[str] = None
        self.is_admin: bool = False

        container = ttk.Frame(self, padding=12)
        container.pack(fill="both", expand=True)

        self.frames = {}
        for F in (LoginView, AdminView, UserView):
            frame = F(container, self)
            self.frames[F.__name__] = frame
            frame.grid(row=0, column=0, sticky="nsew")

        container.rowconfigure(0, weight=1)
        container.columnconfigure(0, weight=1)

        self.show("LoginView")

    def show(self, name: str) -> None:
        frame = self.frames[name]
        frame.tkraise()
        if hasattr(frame, "on_show"):
            frame.on_show()

    def logout(self) -> None:
        self.user_id = None
        self.username = None
        self.is_admin = False
        self.show("LoginView")


class LoginView(ttk.Frame):
    def __init__(self, parent, app: App) -> None:
        super().__init__(parent)
        self.app = app

        title = ttk.Label(self, text="Cyber Security Training System", font=("Segoe UI", 18, "bold"))
        subtitle = ttk.Label(self, text="Login or Register", font=("Segoe UI", 11))

        form = ttk.Frame(self)
        ttk.Label(form, text="Username").grid(row=0, column=0, sticky="e", padx=6, pady=6)
        ttk.Label(form, text="Password").grid(row=1, column=0, sticky="e", padx=6, pady=6)
        self.ent_user = ttk.Entry(form, width=30)
        self.ent_pass = ttk.Entry(form, width=30, show="•")
        self.ent_user.grid(row=0, column=1, padx=6, pady=6)
        self.ent_pass.grid(row=1, column=1, padx=6, pady=6)

        buttons = ttk.Frame(self)
        ttk.Button(buttons, text="Login", command=self.do_login).pack(side="left", padx=6)
        ttk.Button(buttons, text="Register", command=self.do_register).pack(side="left", padx=6)

        title.pack(pady=(8, 2))
        subtitle.pack(pady=(0, 10))
        form.pack()
        buttons.pack(pady=10)

    def on_show(self) -> None:
        self.ent_user.delete(0, tk.END)
        self.ent_pass.delete(0, tk.END)
        self.ent_user.focus_set()

    def do_login(self) -> None:
        u = self.ent_user.get()
        p = self.ent_pass.get()
        row = authenticate(u, p)
        if not row:
            err("Invalid username or password.")
            return
        self.app.user_id, self.app.is_admin = row
        self.app.username = norm(u)  # store normalized username
        self.app.show("AdminView" if self.app.is_admin else "UserView")

    def do_register(self) -> None:
        u = self.ent_user.get()
        p = self.ent_pass.get()
        ok, msg = register_user(u, p)
        if ok:
            info(msg)
        else:
            err(msg)


class AdminView(ttk.Frame):
    """Admin dashboard: add modules, list users, run/export reports."""
    def __init__(self, parent, app: App) -> None:
        super().__init__(parent)
        self.app = app

        header = ttk.Frame(self)
        ttk.Label(header, text="Admin Dashboard", font=("Segoe UI", 15, "bold")).pack(side="left")
        self.tag = ttk.Label(header, text="", foreground="#666")
        self.tag.pack(side="left", padx=8)
        ttk.Button(header, text="Logout", command=self.app.logout).pack(side="right")
        header.pack(fill="x", pady=(6, 10))

        nb = ttk.Notebook(self)
        self.tab_add = ttk.Frame(nb)
        self.tab_users = ttk.Frame(nb)
        self.tab_reports = ttk.Frame(nb)
        nb.add(self.tab_add, text="Add Module")
        nb.add(self.tab_users, text="Users")
        nb.add(self.tab_reports, text="Reports")
        nb.pack(fill="both", expand=True)

        # --- Add Module
        f = ttk.Frame(self.tab_add, padding=10)
        f.pack(fill="x")
        self.ent_title = self._le(f, "Title", 0)
        self.ent_length = self._le(f, "Length (e.g., 20 min)", 1)
        self.ent_question = self._le(f, "Quiz Question", 2)
        self.ent_answer = self._le(f, "Correct Answer", 3)
        ttk.Button(f, text="Add Module", command=self.add_module).grid(row=4, column=1, sticky="w", pady=(8, 0))

        # --- Users
        u = ttk.Frame(self.tab_users, padding=10)
        u.pack(fill="both", expand=True)
        self.users_list = tk.Listbox(u, height=14)
        self.users_list.pack(fill="both", expand=True)

        # --- Reports
        rtop = ttk.Frame(self.tab_reports, padding=10)
        rtop.pack(fill="x")
        ttk.Label(rtop, text="User: ").pack(side="left")
        self.cmb_users = ttk.Combobox(rtop, state="readonly", width=35)
        self.cmb_users.pack(side="left", padx=6)
        ttk.Button(rtop, text="Completed", command=self.show_completed).pack(side="left", padx=4)
        ttk.Button(rtop, text="Pending", command=self.show_pending).pack(side="left", padx=4)
        ttk.Button(rtop, text="Export Last Report (CSV)", command=self.export_last_report).pack(side="right")

        self.report_out = tk.Text(self.tab_reports, height=16, wrap="word")
        self.report_out.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        # storage for last report export
        self._last_headers: List[str] = []
        self._last_rows: List[Tuple] = []

    def _le(self, parent: ttk.Frame, label: str, row: int) -> ttk.Entry:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="e", padx=6, pady=6)
        e = ttk.Entry(parent, width=48)
        e.grid(row=row, column=1, sticky="w", padx=6, pady=6)
        return e

    def on_show(self) -> None:
        self.tag.config(text=f"(logged in as {self.app.username})")
        self.refresh_users()
        self.refresh_user_combo()
        for e in (self.ent_title, self.ent_length, self.ent_question, self.ent_answer):
            e.delete(0, tk.END)
        self._last_headers, self._last_rows = [], []

    def add_module(self) -> None:
        ok, msg = add_module(
            self.ent_title.get(),
            self.ent_length.get(),
            self.ent_question.get(),
            self.ent_answer.get(),
        )
        if ok:
            info(msg)
            self.refresh_users()
            self.refresh_user_combo()
            for e in (self.ent_title, self.ent_length, self.ent_question, self.ent_answer):
                e.delete(0, tk.END)
        else:
            err(msg)

    def refresh_users(self) -> None:
        self.users_list.delete(0, tk.END)
        for uid, uname, is_admin in list_users():
            role = "admin" if is_admin else "user"
            self.users_list.insert(tk.END, f"{uid}: {uname} ({role})")

    def refresh_user_combo(self) -> None:
        rows = list_users()
        self.cmb_users["values"] = [f"{uid}:{uname}" for uid, uname, _ in rows]
        if rows:
            self.cmb_users.current(0)

    def _selected_uid(self) -> Optional[int]:
        val = self.cmb_users.get().strip()
        if ":" not in val:
            return None
        try:
            return int(val.split(":", 1)[0])
        except ValueError:
            return None

    def show_completed(self) -> None:
        self.report_out.delete("1.0", tk.END)
        uid = self._selected_uid()
        if uid is None:
            warn("Choose a user first.")
            return
        rows = list_completed(uid)
        self._last_headers = ["module_id", "title", "length", "completed_at"]
        self._last_rows = rows.copy()
        if not rows:
            self.report_out.insert(tk.END, "No completed modules.\n")
            return
        self.report_out.insert(tk.END, "Completed (oldest → newest):\n")
        for mid, title, length, t in rows:
            self.report_out.insert(tk.END, f"- [{t}] {mid} • {title} • {length}\n")

    def show_pending(self) -> None:
        self.report_out.delete("1.0", tk.END)
        uid = self._selected_uid()
        if uid is None:
            warn("Choose a user first.")
            return
        rows = list_pending(uid)
        # Convert to a smaller projection for export (no question/answer leakage)
        export_rows = [(mid, title, length, created_at) for (mid, title, length, _q, _a, created_at) in rows]
        self._last_headers = ["module_id", "title", "length", "created_at"]
        self._last_rows = export_rows.copy()
        if not rows:
            self.report_out.insert(tk.END, "No pending modules.\n")
            return
        self.report_out.insert(tk.END, "Pending (by added date):\n")
        for mid, title, length, _q, _a, created_at in rows:
            self.report_out.insert(tk.END, f"- [{created_at}] {mid} • {title} • {length}\n")

    def export_last_report(self) -> None:
        if not self._last_headers or not self._last_rows:
            warn("Run a report first, then export.")
            return
        path = os.path.join(BASE_DIR, "report.csv")
        export_rows_to_csv(path, self._last_headers, self._last_rows)
        info(f"Report exported to:\n{path}")


class UserView(ttk.Frame):
    """User dashboard: see pending/completed and take quiz."""
    def __init__(self, parent, app: App) -> None:
        super().__init__(parent)
        self.app = app

        header = ttk.Frame(self)
        ttk.Label(header, text="My Training", font=("Segoe UI", 15, "bold")).pack(side="left")
        self.tag = ttk.Label(header, text="", foreground="#666")
        self.tag.pack(side="left", padx=8)
        ttk.Button(header, text="Logout", command=self.app.logout).pack(side="right")
        header.pack(fill="x", pady=(6, 10))

        nb = ttk.Notebook(self)
        self.tab_pending = ttk.Frame(nb)
        self.tab_completed = ttk.Frame(nb)
        self.tab_take = ttk.Frame(nb)
        nb.add(self.tab_pending, text="Pending")
        nb.add(self.tab_completed, text="Completed")
        nb.add(self.tab_take, text="Take Quiz")
        nb.pack(fill="both", expand=True)

        # Pending list
        pf = ttk.Frame(self.tab_pending, padding=10)
        pf.pack(fill="both", expand=True)
        self.pending_list = tk.Listbox(pf, height=14)
        self.pending_list.pack(fill="both", expand=True)

        # Completed list
        cf = ttk.Frame(self.tab_completed, padding=10)
        cf.pack(fill="both", expand=True)
        self.completed_list = tk.Listbox(cf, height=14)
        self.completed_list.pack(fill="both", expand=True)

        # Take Quiz
        tf = ttk.Frame(self.tab_take, padding=10)
        tf.pack(fill="x")
        ttk.Label(tf, text="Select pending module: ").grid(row=0, column=0, sticky="w")
        self.cmb_pending = ttk.Combobox(tf, state="readonly", width=40)
        self.cmb_pending.grid(row=0, column=1, padx=6, pady=6, sticky="w")
        ttk.Button(tf, text="Load Question", command=self.load_question).grid(row=0, column=2, padx=6)

        ttk.Label(tf, text="Question").grid(row=1, column=0, sticky="e")
        self.ent_question = ttk.Entry(tf, width=58, state="readonly")
        self.ent_question.grid(row=1, column=1, columnspan=2, sticky="w", padx=6, pady=6)

        ttk.Label(tf, text="Your Answer").grid(row=2, column=0, sticky="e")
        self.ent_answer = ttk.Entry(tf, width=58)
        self.ent_answer.grid(row=2, column=1, columnspan=2, sticky="w", padx=6, pady=6)

        ttk.Button(tf, text="Submit Answer", command=self.submit_answer).grid(row=3, column=1, sticky="w", pady=(6, 0))

        # cached selection
        self._loaded_mid: Optional[int] = None
        self._correct_answer: Optional[str] = None

    def on_show(self) -> None:
        self.tag.config(text=f"(logged in as {self.app.username})")
        self.refresh_lists()
        self.refresh_combo()
        self._loaded_mid, self._correct_answer = None, None
        self.ent_question.configure(state="normal")
        self.ent_question.delete(0, tk.END)
        self.ent_question.configure(state="readonly")
        self.ent_answer.delete(0, tk.END)

    def refresh_lists(self) -> None:
        self.pending_list.delete(0, tk.END)
        for mid, title, length, *_ in list_pending(self.app.user_id):
            self.pending_list.insert(tk.END, f"{mid}: {title} ({length})")

        self.completed_list.delete(0, tk.END)
        for mid, title, length, t in list_completed(self.app.user_id):
            self.completed_list.insert(tk.END, f"{mid}: {title} ({length}) • {t}")

    def refresh_combo(self) -> None:
        rows = list_pending(self.app.user_id)
        self.cmb_pending["values"] = [f"{mid}:{title}" for (mid, title, *_rest) in rows]
        if rows:
            self.cmb_pending.current(0)
        else:
            self.cmb_pending.set("")

    def _selected_mid(self) -> Optional[int]:
        val = self.cmb_pending.get().strip()
        if ":" not in val:
            return None
        try:
            return int(val.split(":", 1)[0])
        except ValueError:
            return None

    def load_question(self) -> None:
        mid = self._selected_mid()
        if mid is None:
            warn("Select a pending module first.")
            return
        for row in list_pending(self.app.user_id):
            if row[0] == mid:
                # row = (mid, title, length, question, answer, created_at)
                question, answer = row[3], row[4]
                self.ent_question.configure(state="normal")
                self.ent_question.delete(0, tk.END)
                self.ent_question.insert(0, question)
                self.ent_question.configure(state="readonly")
                self._loaded_mid = mid
                self._correct_answer = answer
                break

    def submit_answer(self) -> None:
        if self._loaded_mid is None or self._correct_answer is None:
            warn("Load a question first.")
            return
        user_ans = norm(self.ent_answer.get())
        corr = norm(self._correct_answer)
        if user_ans == corr:
            if mark_completed(self.app.user_id, self._loaded_mid):
                info("✅ Correct! Module marked as completed.")
                self.refresh_lists()
                self.refresh_combo()
                self.ent_answer.delete(0, tk.END)
                self.ent_question.configure(state="normal")
                self.ent_question.delete(0, tk.END)
                self.ent_question.configure(state="readonly")
                self._loaded_mid, self._correct_answer = None, None
            else:
                warn("This module may already be completed.")
        else:
            warn("❌ Incorrect. Please try again.")


# ----------------------------------- Main ------------------------------------

def main() -> None:
    init_db()
    app = App()
    app.mainloop()

if __name__ == "__main__":
    main()
