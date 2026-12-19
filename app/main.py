import os

import flet as ft
import httpx
from dotenv import load_dotenv

load_dotenv()
API_URL = os.environ.get("API_URL", "http://127.0.0.1:8000")


def main(page: ft.Page):
    page.title = "Dosely"
    page.scroll = ft.ScrollMode.AUTO

    # The login token lives here while the app is open.
    state = {"token": None, "name": ""}

    # ---------- Helpers ----------

    def call(method, path, json=None):
        """Send a request to the server. Returns (ok, data)."""
        headers = {}
        if state["token"]:
            headers["Authorization"] = f"Bearer {state['token']}"
        try:
            response = httpx.request(method, API_URL + path, json=json, headers=headers)
        except httpx.HTTPError:
            return False, "Can't reach the server. Is it running?"
        if response.status_code == 401 and state["token"]:
            # Token expired: go back to the login screen.
            state["token"] = None
            show_login()
            return False, "Please log in again"
        data = response.json()
        if response.is_success:
            return True, data
        detail = data.get("detail", "Something went wrong")
        if isinstance(detail, list):  # FastAPI validation error
            detail = "Please check what you typed"
        return False, detail

    def message(text):
        page.show_dialog(ft.SnackBar(ft.Text(text)))

    # V2: colors for the dangerous mix warnings.
    SEVERITY_COLORS = {"high": ft.Colors.RED, "medium": ft.Colors.ORANGE, "low": ft.Colors.AMBER}

    def warning_text(severity, title, text):
        return ft.Text(f"{severity.upper()} RISK: {title}. {text}",
                       color=SEVERITY_COLORS.get(severity), size=16)

    def show(screen_title, *controls):
        """Clear the page and show one screen."""
        page.controls.clear()
        page.add(ft.Text(screen_title, size=24, weight=ft.FontWeight.BOLD), *controls)

    # ---------- Login / sign up ----------

    def show_login():
        page.navigation_bar = None
        name = ft.TextField(label="Name (only for sign up)")
        email = ft.TextField(label="Email")
        password = ft.TextField(label="Password", password=True, can_reveal_password=True)

        def do_login(e):
            ok, data = call("POST", "/login", {"email": email.value, "password": password.value})
            if not ok:
                return message(data)
            state["token"] = data["access_token"]
            state["name"] = data["name"]
            page.navigation_bar = nav
            go_home()

        def do_signup(e):
            ok, data = call("POST", "/signup",
                            {"name": name.value, "email": email.value, "password": password.value})
            if not ok:
                return message(data)
            message("Account created. Logging you in...")
            do_login(e)

        show("Dosely", name, email, password,
             ft.Row([ft.Button("Log in", on_click=do_login),
                     ft.TextButton("Sign up", on_click=do_signup)]))

    # ---------- My medications ----------

    def go_home():
        nav.selected_index = 0  # highlight "My meds" in the bottom bar
        show_my_meds()

    def show_my_meds():
        ok, meds = call("GET", "/my-medications")
        if not ok:
            return message(meds)

        def take(med_id):
            ok, data = call("POST", f"/my-medications/{med_id}/take")
            message("Saved: you took it" if ok else data)
            show_my_meds()

        def set_pills(med_id, field):
            # V2: the user counted the pills or bought a new pack.
            if not field.value.strip().isdigit():
                return message("Type a number, like 30")
            ok, data = call("PUT", f"/my-medications/{med_id}/pills",
                            {"pills_left": int(field.value)})
            message("Pills saved" if ok else data)
            show_my_meds()

        cards = []
        for med in meds:
            last = med["last_taken"] or "never"
            dose = f"My dose: {med['dose']}\n" if med["dose"] else ""
            pills = "" if med["pills_left"] is None else f" · Pills left: {med['pills_left']}"
            pills_field = ft.TextField(label="Pills left", width=120, dense=True)
            cards.append(ft.Card(ft.Column([
                ft.ListTile(
                    title=ft.Text(f"{med['name']} {med['strength'] or ''}"),
                    subtitle=ft.Text(f"Expires {med['expiry_date']} · Last taken: {last}{pills}\n"
                                     f"{dose}{med['instructions'] or ''}"),
                    is_three_line=True,
                    trailing=ft.Button("I took it", on_click=lambda e, i=med["id"]: take(i)),
                ),
                ft.Row([pills_field,
                        ft.TextButton("Save pills",
                                      on_click=lambda e, i=med["id"], f=pills_field: set_pills(i, f))]),
            ])))
        if not cards:
            cards.append(ft.Text("Your list is empty. Scan a tag to add a drug."))
        show(f"Hi {state['name']}, your medications", *cards)

    # ---------- Scan a tag ----------

    def show_scan():
        code = ft.TextField(label="Tag code (e.g. NFC-001)")
        result = ft.Column()

        def do_scan(e):
            ok, data = call("GET", f"/scan/{code.value.strip()}")
            result.controls.clear()
            if not ok:
                message(data)
                return page.update()
            bottle = data["bottle"]  # the drug info + this bottle's expiry date
            result.controls.append(ft.Text(f"{bottle['name']} {bottle['strength'] or ''}", size=18))
            result.controls.append(ft.Text(f"Expires {bottle['expiry_date']}"))
            result.controls.append(ft.Text(bottle["instructions"] or ""))
            # V2: warn if this drug is risky with a drug already in my list.
            for w in data["warnings"]:
                result.controls.append(
                    warning_text(w["severity"], f"with {w['with_drug']}", w["message"]))
            if data["my_medication_id"] is None:
                dose = ft.TextField(label="My dose (optional)")
                pills = ft.TextField(label="Pills in the bottle (optional)")

                def do_add(e):
                    count = pills.value.strip()
                    if count and not count.isdigit():
                        return message("Pills must be a number, like 30")
                    ok, msg = call("POST", "/my-medications",
                                   {"nfc_code": bottle["nfc_code"], "dose": dose.value or None,
                                    "pills_left": int(count) if count else None})
                    if not ok:
                        return message(msg)
                    if msg["warnings"]:
                        message(f"{bottle['name']} added. Check the risky mix in Alerts.")
                    else:
                        message(f"{bottle['name']} added to your list")
                    go_home()

                result.controls += [dose, pills, ft.Button("Add to my list", on_click=do_add)]
            else:
                def do_remove(e):
                    ok, msg = call("DELETE", f"/my-medications/{data['my_medication_id']}")
                    if not ok:
                        return message(msg)
                    message(f"{bottle['name']} removed from your list")
                    go_home()

                result.controls += [ft.Text("This bottle is already in your list."),
                                    ft.Button("Remove from my list", on_click=do_remove)]
            page.update()

        show("Scan a tag", code, ft.Button("Scan", on_click=do_scan), result)

    # ---------- Expiry alerts ----------

    def show_alerts():
        ok, alerts = call("GET", "/alerts/expiry")
        if not ok:
            return message(alerts)
        ok, mixes = call("GET", "/alerts/interactions")
        if not ok:
            return message(mixes)
        # V2: risky mixes first, they matter more than expiry dates.
        rows = [warning_text(m["severity"], f"{m['drug_a']} + {m['drug_b']}", m["message"])
                for m in mixes]
        for a in alerts:
            if a["expired"]:
                text, color = f"{a['name']}: EXPIRED on {a['expiry_date']}", ft.Colors.RED
            else:
                text, color = f"{a['name']}: expires in {a['days_left']} days", ft.Colors.ORANGE
            rows.append(ft.Text(text, color=color, size=16))
        if not rows:
            rows.append(ft.Text("No risky mixes, and nothing expires soon."))
        show("Alerts", *rows)

    # ---------- Shopping list (V2) ----------

    def show_shopping():
        ok, items = call("GET", "/shopping-list")
        if not ok:
            return message(items)
        new_item = ft.TextField(label="Add something to buy", expand=True)

        def do_add(e):
            if not new_item.value.strip():
                return
            ok, data = call("POST", "/shopping-list", {"item": new_item.value})
            if not ok:
                return message(data)
            show_shopping()

        def bought(item_id):
            ok, data = call("DELETE", f"/shopping-list/{item_id}")
            if not ok:
                return message(data)
            show_shopping()

        rows = []
        for it in items:
            if it["auto"]:
                # Added by the server. It leaves the list after a refill on "My meds".
                rows.append(ft.ListTile(title=ft.Text(it["item"]),
                                        subtitle=ft.Text(it["reason"], color=ft.Colors.ORANGE)))
            else:
                rows.append(ft.ListTile(
                    title=ft.Text(it["item"]),
                    trailing=ft.TextButton("Bought", on_click=lambda e, i=it["id"]: bought(i)),
                ))
        if not rows:
            rows.append(ft.Text("Nothing to buy."))
        show("Shopping list", ft.Row([new_item, ft.Button("Add", on_click=do_add)]), *rows)

    # ---------- History ----------

    def show_history():
        ok, items = call("GET", "/history")
        if not ok:
            return message(items)
        words = {"added": "Added", "removed": "Removed", "took": "Took", "refilled": "Refilled"}
        rows = [ft.Text(f"{h['created_at']}  {words.get(h['action'], h['action'])} {h['drug_name']}")
                for h in items]
        if not rows:
            rows.append(ft.Text("No actions yet."))
        show("History", *rows)

    # ---------- Bottom navigation (after login) ----------

    def logout():
        state["token"] = None
        show_login()

    screens = [show_my_meds, show_scan, show_alerts, show_shopping, show_history, logout]

    nav = ft.NavigationBar(
        destinations=[
            ft.NavigationBarDestination(icon=ft.Icons.MEDICATION, label="My meds"),
            ft.NavigationBarDestination(icon=ft.Icons.NFC, label="Scan"),
            ft.NavigationBarDestination(icon=ft.Icons.WARNING_AMBER, label="Alerts"),
            ft.NavigationBarDestination(icon=ft.Icons.SHOPPING_CART, label="Shopping"),
            ft.NavigationBarDestination(icon=ft.Icons.HISTORY, label="History"),
            ft.NavigationBarDestination(icon=ft.Icons.LOGOUT, label="Log out"),
        ],
        on_change=lambda e: screens[e.control.selected_index](),
    )

    show_login()


ft.run(main)
