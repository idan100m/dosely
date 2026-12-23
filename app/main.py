import asyncio
import os
from datetime import datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

import flet as ft
import httpx
from dotenv import load_dotenv

load_dotenv()
API_URL = os.environ.get("API_URL", "http://127.0.0.1:8000")

# ---------- Colors (all in one place, change them here) ----------
# Two color sets. Pick one in .env with DOSELY_THEME=navy or DOSELY_THEME=sky.
THEMES = {
    "navy": {
        "background": "#1B2463",   # page behind everything
        "panel": "#F3F4FA",        # tiles and boxes (off-white)
        "icon": "#5F6B9E",         # big icons on the tiles
        "accent": "#EC3A72",       # the Scan button and small highlights
        "header_text": "#FFFFFF",  # big text on the background
        "header_soft": "#AEB6DD",  # small text on the background
        "text": "#1E2550",         # text inside tiles and boxes
    },
    "sky": {
        "background": "#6DB6DF",
        "panel": "#FAF8F2",
        "icon": "#5E9C76",
        "accent": "#4E9F64",
        "header_text": "#FFFFFF",
        "header_soft": "#E8F5FB",
        "text": "#2E3A40",
    },
}
COLORS = THEMES[os.environ.get("DOSELY_THEME", "navy")]

# Warnings keep their own colors in every theme, so they always stand out.
SEVERITY_COLORS = {"high": ft.Colors.RED, "medium": ft.Colors.ORANGE, "low": ft.Colors.AMBER_800}


def local_timezone() -> str:
    # The server needs our time zone name (like "Asia/Jerusalem") to know
    # what "08:00" means for us. On Linux, /etc/localtime points to it.
    if os.environ.get("TIMEZONE"):
        return os.environ["TIMEZONE"]
    path = os.path.realpath("/etc/localtime")
    if "zoneinfo/" in path:
        return path.split("zoneinfo/", 1)[1]
    return "UTC"


TIMEZONE = local_timezone()


def pick_timezone(page: ft.Page) -> str:
    # On the web this code runs on a server, maybe in another country, so web.py
    # puts the visitor's time zone in the address: /?tz=Asia/Jerusalem
    if not page.web:
        return TIMEZONE
    try:
        tz = page.query.get("tz")
        ZoneInfo(tz)  # fails if there is no such time zone
        return tz
    except Exception:
        return TIMEZONE


def soft_shadow():
    # A light shadow under tiles and boxes, so they look raised.
    return ft.BoxShadow(blur_radius=14, spread_radius=0, offset=ft.Offset(0, 4),
                        color=ft.Colors.with_opacity(0.18, ft.Colors.BLACK))


def make_theme():
    return ft.Theme(
        color_scheme_seed=COLORS["background"],
        color_scheme=ft.ColorScheme(primary=COLORS["background"], on_surface=COLORS["text"]),
        navigation_bar_theme=ft.NavigationBarTheme(
            bgcolor=COLORS["panel"],
            indicator_color=ft.Colors.with_opacity(0.15, COLORS["background"]),
        ),
    )


def main(page: ft.Page):
    page.title = "Dosely"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.theme = make_theme()
    page.bgcolor = COLORS["background"]
    page.padding = 20
    page.scroll = ft.ScrollMode.AUTO

    # The login token lives here while the app is open.
    # "online" and "closed" tell the reminder check if anybody is still looking.
    state = {"token": None, "name": "", "online": True, "closed": False}

    timezone = pick_timezone(page)
    zone = ZoneInfo(timezone)

    def now():
        # The time where the user is, not where the server is.
        return datetime.now(zone)

    # ---------- Helpers ----------

    def call(method, path, json=None):
        """Send a request to the server. Returns (ok, data)."""
        headers = {}
        if state["token"]:
            headers["Authorization"] = f"Bearer {state['token']}"
        try:
            response = httpx.request(method, API_URL + path, json=json, headers=headers,
                                     timeout=30)  # a small free server can be slow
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

    def warning_text(severity, title, text):
        return ft.Text(f"{severity.upper()} RISK: {title}. {text}",
                       color=SEVERITY_COLORS.get(severity), size=16)

    def panel(*controls):
        # A rounded off-white box. Every screen puts its content in one.
        return ft.Container(
            ft.Column(list(controls), spacing=12),
            bgcolor=COLORS["panel"], border_radius=20, padding=20, shadow=soft_shadow(),
        )

    def show(screen_title, *controls):
        """Clear the page and show one screen: a title, then a box with the content."""
        page.controls.clear()
        page.add(
            ft.Text(screen_title, size=26, weight=ft.FontWeight.BOLD, color=COLORS["header_text"]),
            panel(*controls),
        )

    # ---------- First page: log in / sign up ----------

    def feature(icon, title, text):
        # One line in the "what can it do" list: a round icon and two texts.
        return ft.Row([
            ft.Container(ft.Icon(icon, color=COLORS["header_text"], size=22),
                         bgcolor=ft.Colors.with_opacity(0.15, ft.Colors.WHITE),
                         border_radius=12, padding=10),
            ft.Column([
                ft.Text(title, size=16, weight=ft.FontWeight.BOLD, color=COLORS["header_text"]),
                ft.Text(text, size=14, color=COLORS["header_soft"]),
            ], spacing=2, expand=True),
        ])

    def show_login():
        page.navigation_bar = None
        # One form for both jobs. "signup" says which one it shows now.
        form = {"signup": False}

        def field(label, icon, hint, **more):
            return ft.TextField(label=label, prefix_icon=icon, autofill_hints=hint,
                                border_radius=12, filled=True, fill_color=ft.Colors.WHITE,
                                border_color=ft.Colors.with_opacity(0.4, COLORS["icon"]),
                                on_submit=lambda e: submit(), **more)  # Enter sends the form

        name = field("Name", ft.Icons.PERSON_OUTLINE, ft.AutofillHint.NAME)
        email = field("Email", ft.Icons.MAIL_OUTLINE, ft.AutofillHint.EMAIL,
                      keyboard_type=ft.KeyboardType.EMAIL)
        password = field("Password", ft.Icons.LOCK_OUTLINE, ft.AutofillHint.PASSWORD,
                         password=True, can_reveal_password=True)

        title = ft.Text(size=24, weight=ft.FontWeight.BOLD, color=COLORS["text"])
        subtitle = ft.Text(size=15, color=COLORS["icon"])
        error = ft.Text(size=14, color=ft.Colors.RED_700, visible=False)
        main_button = ft.Button(
            height=50,
            style=ft.ButtonStyle(bgcolor=COLORS["accent"], color=ft.Colors.WHITE,
                                 shape=ft.RoundedRectangleBorder(radius=12),
                                 text_style=ft.TextStyle(size=16, weight=ft.FontWeight.BOLD)),
            on_click=lambda e: submit(),
        )
        question = ft.Text(color=COLORS["icon"])
        switch_button = ft.TextButton(
            style=ft.ButtonStyle(text_style=ft.TextStyle(weight=ft.FontWeight.BOLD)),
            on_click=lambda e: set_mode(not form["signup"]),
        )

        def set_mode(signup):
            # Change the words in the box, and show the name only for sign up.
            form["signup"] = signup
            name.visible = signup
            error.visible = False
            title.value = "Create your account" if signup else "Welcome back"
            subtitle.value = ("It takes less than a minute." if signup
                              else "Log in to see your medicines.")
            main_button.content = "Sign up" if signup else "Log in"
            question.value = "Already have an account?" if signup else "New to Dosely?"
            switch_button.content = "Log in" if signup else "Create an account"
            page.update()

        def show_error(text):
            error.value = text
            error.visible = True
            page.update()

        def submit():
            if main_button.disabled:  # already waiting for the server
                return
            if form["signup"] and not name.value.strip():
                return show_error("Please type your name")
            if "@" not in email.value:
                return show_error("Please type your email")
            if not password.value:
                return show_error("Please type your password")
            # The free server can be slow, so show that something is happening.
            error.visible = False
            main_button.disabled = True
            main_button.content = "One moment..."
            page.update()
            problem = send_form()
            if problem:
                main_button.disabled = False
                main_button.content = "Sign up" if form["signup"] else "Log in"
                show_error(problem)

        def send_form():
            """Sign up if needed, then log in. Returns the problem, or None if all is well."""
            if form["signup"]:
                ok, data = call("POST", "/signup", {"name": name.value, "email": email.value,
                                                    "password": password.value})
                if not ok:
                    return data
                set_mode(False)  # the account exists now, so a retry should only log in
            ok, data = call("POST", "/login", {"email": email.value, "password": password.value})
            if not ok:
                return data
            state["token"] = data["access_token"]
            state["name"] = data["name"]
            page.on_resize = None  # only this page changes its layout
            page.navigation_bar = nav
            go_home()

        logo = ft.Row([ft.Image(src="logo.svg", width=40, height=40),
                       ft.Text("Dosely", size=24, weight=ft.FontWeight.BOLD,
                               color=COLORS["header_text"])])
        picture = ft.Image(src="hero.svg", height=270, fit=ft.BoxFit.CONTAIN,
                           semantics_label="A medicine bottle being scanned by a phone")
        features = ft.Column([
            feature(ft.Icons.NFC, "Scan to add",
                    "The tag on the bottle fills in the medicine and its expiry date."),
            feature(ft.Icons.ALARM, "Reminders",
                    "A pop-up when it is time for a dose, while Dosely is open."),
            feature(ft.Icons.WARNING_AMBER_ROUNDED, "Warnings",
                    "See what expires soon, and some risky mixes."),
        ], spacing=16)
        form_box = ft.Container(
            ft.AutofillGroup(ft.Column([
                title, subtitle, name, email, password, error, main_button,
                ft.Row([question, switch_button], alignment=ft.MainAxisAlignment.CENTER,
                       spacing=0, wrap=True),
            ], spacing=14, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)),
            bgcolor=COLORS["panel"], border_radius=24, padding=28, shadow=soft_shadow(),
        )
        footer = ft.Row([
            ft.Text("Demo project, not medical advice.", size=13, color=COLORS["header_soft"]),
            ft.TextButton("See the code on GitHub", url="https://github.com/idan100m/dosely",
                          style=ft.ButtonStyle(color=COLORS["header_text"])),
        ], alignment=ft.MainAxisAlignment.CENTER, wrap=True)

        def intro(title_size):
            return [
                ft.Text("All your medicines in one place", size=title_size,
                        weight=ft.FontWeight.BOLD, color=COLORS["header_text"]),
                ft.Text("Keep a list of what you take, log every dose, "
                        "and know what expires soon.", size=17, color=COLORS["header_soft"]),
            ]

        def is_wide():
            return (page.width or 0) >= 900

        def draw():
            form["wide"] = is_wide()
            if form["wide"]:
                # Computer: the text and picture on the left, the form on the right.
                left = ft.Column([*intro(44), picture, features], spacing=18, expand=True)
                form_box.width = 420
                body = [logo, ft.Row([left, form_box], spacing=60), footer]
            else:
                # Phone: everything in one column, with the form near the top.
                form_box.width = None
                body = [logo, *intro(30), form_box, picture, features, footer]
            page.controls.clear()
            page.add(ft.Row([ft.Container(
                ft.Column(body, spacing=24, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                expand=True, padding=ft.Padding.symmetric(horizontal=side_space()),
            )]))

        def side_space():
            # On a big screen, keep the page in the middle and not wider than 1120.
            return max(0, ((page.width or 0) - 40 - 1120) / 2)

        def on_resize(e):
            # Draw again only when needed. On a phone, opening the keyboard also
            # calls this, and drawing again there would close it.
            if form["wide"] or is_wide():
                draw()

        page.on_resize = on_resize
        set_mode(False)
        draw()

    # ---------- Home ----------

    def go_home():
        nav.selected_index = 0  # highlight "Home" in the bottom bar
        show_home()

    def greeting():
        hour = now().hour
        if hour < 12:
            return "GOOD MORNING,"
        if hour < 18:
            return "GOOD AFTERNOON,"
        return "GOOD EVENING,"

    def reminder_card(r):
        # One small card in the "Today" strip.
        words = {"taken": "Taken", "due": "Due now", "upcoming": "Later today"}
        return ft.Container(
            ft.Row([
                ft.Icon(ft.Icons.ALARM, color=COLORS["accent"], size=30),
                ft.Column([
                    ft.Text(r["name"], weight=ft.FontWeight.BOLD, color=COLORS["text"], size=16),
                    ft.Text(f"{r['time'][:5]} · {words.get(r['status'], r['status'])}",
                            color=COLORS["icon"]),
                ], spacing=2),
            ]),
            bgcolor=COLORS["panel"], border_radius=14, padding=14, width=230,
            shadow=soft_shadow(),
        )

    def tile(icon, label, on_click):
        # One big square button in the home grid.
        return ft.Container(
            ft.Column(
                [ft.Icon(icon, size=60, color=COLORS["icon"]),
                 ft.Text(label, size=16, weight=ft.FontWeight.W_600, color=COLORS["text"])],
                alignment=ft.MainAxisAlignment.CENTER,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            bgcolor=COLORS["panel"], border_radius=18, height=150, expand=True,
            shadow=soft_shadow(), on_click=lambda e: on_click(),
        )

    def show_home():
        ok, today = call("GET", f"/reminders/today?tz={timezone}")
        if not ok:
            today = []

        search = ft.TextField(
            hint_text="Search a medicine, like Acamol", prefix_icon=ft.Icons.SEARCH,
            border_radius=14, filled=True, expand=True,
            fill_color=ft.Colors.with_opacity(0.15, ft.Colors.WHITE),
            border_color=ft.Colors.TRANSPARENT, color=COLORS["header_text"],
            hint_style=ft.TextStyle(color=COLORS["header_soft"]),
            on_submit=lambda e: show_find(e.control.value),
        )
        if today:
            strip = ft.Row([reminder_card(r) for r in today], scroll=ft.ScrollMode.AUTO)
        else:
            strip = ft.Text("No reminders today.", color=COLORS["header_soft"])

        page.controls.clear()
        page.add(
            ft.Text(greeting(), size=14, color=COLORS["header_soft"],
                    weight=ft.FontWeight.W_500),
            ft.Text(state["name"], size=30, weight=ft.FontWeight.BOLD,
                    color=COLORS["header_text"]),
            ft.Row([search]),  # in a Row, expand=True makes it full width
            ft.Text("Today", size=14, color=COLORS["header_soft"]),
            strip,
            ft.Row([tile(ft.Icons.MEDICATION_OUTLINED, "My meds", show_my_meds),
                    tile(ft.Icons.NFC, "Scan", go_scan)]),
            ft.Row([tile(ft.Icons.WARNING_AMBER_ROUNDED, "Alerts", show_alerts),
                    tile(ft.Icons.SHOPPING_CART_OUTLINED, "Shopping", show_shopping)]),
            ft.Row([tile(ft.Icons.ALARM, "Reminders", go_reminders),
                    tile(ft.Icons.EVENT_NOTE_OUTLINED, "Daily log", show_daily_log)]),
        )

    # ---------- My medications ----------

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
            cards.append(ft.Text("Your list is empty. Search for a medicine or scan a tag to add one."))
        show(f"Hi {state['name']}, your medications",
             ft.Button("Find a medicine", icon=ft.Icons.SEARCH, on_click=lambda e: show_find()),
             *cards)

    # ---------- Find a medicine ----------

    def show_find(search_text=""):
        # quote: make the text safe inside an address (spaces, Hebrew letters, "&").
        ok, drugs = call("GET", f"/drugs?search={quote(search_text)}")
        if not ok:
            return message(drugs)
        search = ft.TextField(label="Medicine name", value=search_text, expand=True,
                              on_submit=lambda e: show_find(e.control.value))
        rows = [ft.Row([search, ft.Button("Search", on_click=lambda e: show_find(search.value))])]
        for drug in drugs:
            names = f"Also called: {', '.join(drug['other_names'])}\n" if drug["other_names"] else ""
            rows.append(ft.ListTile(
                title=ft.Text(f"{drug['name']} {drug['strength'] or ''}"),
                subtitle=ft.Text(f"{names}{drug['instructions'] or ''}"),
                trailing=ft.Button("Add", on_click=lambda e, d=drug: show_add_found(d)),
            ))
        if not drugs:
            rows.append(ft.Text("No medicine with that name. Check the spelling, "
                                "or try the active ingredient written on the box."))
        show("Find a medicine", *rows)

    def show_add_found(drug):
        # The user clicks the date in a small calendar, so it is never in a wrong format.
        picked = {"date": None}

        def date_picked(e):
            # The browser sends midnight of that day, maybe written in UTC. In Israel that is
            # still the evening before, so go back to the user's time zone to get the right day.
            value = e.control.value
            if value.tzinfo is not None:
                value = value.astimezone(zone)
            picked["date"] = value.date()
            expiry.value = picked["date"].strftime("%d.%m.%Y")
            expiry.update()

        today = now().date()
        calendar = ft.DatePicker(
            help_text="Expiry date on the box",
            entry_mode=ft.DatePickerEntryMode.CALENDAR_ONLY,
            current_date=today,
            first_date=today - timedelta(days=5 * 365),  # an old box can be expired already
            last_date=today + timedelta(days=10 * 365),
            on_change=date_picked,
        )
        expiry = ft.TextField(label="Expiry date", read_only=True,
                              helper="Only a month on the box? Pick its last day.",
                              suffix_icon=ft.Icons.CALENDAR_MONTH,
                              on_click=lambda e: page.show_dialog(calendar))
        dose = ft.TextField(label="My dose (optional)")
        pills = ft.TextField(label="Pills in the box (optional)")

        def do_add(e):
            if picked["date"] is None:
                return message("Pick the expiry date first")
            count = pills.value.strip()
            if count and not count.isdigit():
                return message("Pills must be a number, like 30")
            ok, data = call("POST", "/my-medications/from-search",
                            {"drug_id": drug["id"], "expiry_date": picked["date"].isoformat(),
                             "dose": dose.value or None,
                             "pills_left": int(count) if count else None})
            if not ok:
                return message(data)
            if data["warnings"]:
                message(f"{drug['name']} added. Check the risky mix in Alerts.")
            else:
                message(f"{drug['name']} added to your list")
            go_home()

        show(f"Add {drug['name']}", ft.Text(drug["instructions"] or ""), expiry, dose, pills,
             ft.Row([ft.Button("Add to my list", on_click=do_add),
                     ft.TextButton("Back", on_click=lambda e: show_find(drug["name"]))]))

    # ---------- Scan a tag ----------

    def go_scan():
        nav.selected_index = 2
        show_scan()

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

    # ---------- Alerts ----------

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
            rows.append(ft.Text("No risky mixes found, and nothing expires soon."))
        # The search has many drugs, but we know only a few risky pairs. Say so,
        # so that nobody thinks "no warning" means "safe".
        rows.append(ft.Text("Dosely knows only a few risky mixes. "
                            "Always ask a doctor or pharmacist.", color=COLORS["icon"]))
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

    # ---------- Reminders (V2) ----------

    DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

    def go_reminders():
        nav.selected_index = 1
        show_reminders()

    def show_reminders():
        ok, today = call("GET", f"/reminders/today?tz={timezone}")
        if not ok:
            return message(today)
        ok, reminders = call("GET", "/reminders")
        if not ok:
            return message(reminders)
        ok, meds = call("GET", "/my-medications")
        if not ok:
            return message(meds)

        def take(med_id):
            ok, data = call("POST", f"/my-medications/{med_id}/take")
            message("Saved: you took it" if ok else data)
            show_reminders()

        def remove(reminder_id):
            ok, data = call("DELETE", f"/reminders/{reminder_id}")
            if not ok:
                return message(data)
            show_reminders()

        # Today: what is taken, what is due now, what comes later.
        rows = [ft.Text("Today", size=18, weight=ft.FontWeight.BOLD)]
        for r in today:
            if r["status"] == "taken":
                status = ft.Text("Taken", color=ft.Colors.GREEN_700)
            elif r["status"] == "due":
                status = ft.Button("I took it",
                                   on_click=lambda e, m=r["my_medication_id"]: take(m))
            else:
                status = ft.Text("Later today")
            rows.append(ft.ListTile(title=ft.Text(f"{r['time'][:5]}  {r['name']}"),
                                    trailing=status))
        if not today:
            rows.append(ft.Text("No reminders today."))

        # All my reminders, with a delete button.
        rows.append(ft.Text("All reminders", size=18, weight=ft.FontWeight.BOLD))
        for r in reminders:
            days = "Every day" if len(r["days"]) == 7 else ", ".join(DAY_NAMES[d] for d in r["days"])
            rows.append(ft.ListTile(
                title=ft.Text(f"{r['time'][:5]}  {r['name']}"),
                subtitle=ft.Text(days),
                trailing=ft.IconButton(ft.Icons.DELETE_OUTLINE,
                                       on_click=lambda e, i=r["id"]: remove(i)),
            ))

        # Add a new reminder: pick a drug, type a time. It repeats every day.
        drug = ft.Dropdown(label="Drug", options=[
            ft.DropdownOption(key=str(m["id"]), text=m["name"]) for m in meds])
        at = ft.TextField(label="Time, like 08:00", width=160)

        def do_add(e):
            if not drug.value:
                return message("Pick a drug")
            ok, data = call("POST", "/reminders",
                            {"my_medication_id": int(drug.value), "time": at.value.strip()})
            if not ok:
                return message(data)
            message("Reminder saved")
            show_reminders()

        rows += [ft.Text("New reminder", size=18, weight=ft.FontWeight.BOLD),
                 drug, at, ft.Button("Add reminder", on_click=do_add)]
        show("Reminders", *rows)

    async def reminder_loop():
        # Runs in the background: every minute, ask the server what is due,
        # and show a pop-up once for each reminder.
        shown = set()  # (day, reminder id) we already showed
        while not state["closed"]:
            if state["token"] and state["online"]:
                # to_thread: wait for the answer without blocking the app.
                ok, due = await asyncio.to_thread(call, "GET", f"/reminders/due?tz={timezone}")
                if ok:
                    for r in due:
                        key = (now().date(), r["id"])
                        if key not in shown:
                            shown.add(key)
                            show_reminder_popup(r)
            await asyncio.sleep(60)

    def show_reminder_popup(r):
        def took(e):
            page.pop_dialog()
            ok, data = call("POST", f"/my-medications/{r['my_medication_id']}/take")
            message("Saved: you took it" if ok else data)

        dose = f" ({r['dose']})" if r["dose"] else ""
        page.show_dialog(ft.AlertDialog(
            title=ft.Text(f"Time for {r['name']}"),
            content=ft.Text(f"{r['time'][:5]}{dose}"),
            actions=[ft.Button("I took it", on_click=took),
                     ft.TextButton("Later", on_click=lambda e: page.pop_dialog())],
        ))

    # ---------- Daily log (V2) ----------

    MOOD_ICONS = [ft.Icons.SENTIMENT_VERY_DISSATISFIED, ft.Icons.SENTIMENT_DISSATISFIED,
                  ft.Icons.SENTIMENT_NEUTRAL, ft.Icons.SENTIMENT_SATISFIED,
                  ft.Icons.SENTIMENT_VERY_SATISFIED]

    def show_daily_log(day=None):
        day = day or now().date()
        ok, log = call("GET", f"/daily-log/{day.isoformat()}?tz={timezone}")
        if not ok:
            return message(log)
        picked = {"mood": log["mood"]}
        note = ft.TextField(label="Note (how do you feel?)", value=log["note"] or "",
                            multiline=True, min_lines=2)

        def mood_button(number):
            selected = picked["mood"] == number
            return ft.IconButton(
                MOOD_ICONS[number - 1], icon_size=36,
                icon_color=COLORS["accent"] if selected else COLORS["icon"],
                on_click=lambda e: pick(number),
            )

        moods = ft.Row([mood_button(n) for n in range(1, 6)])

        def pick(number):
            picked["mood"] = number
            moods.controls = [mood_button(n) for n in range(1, 6)]
            page.update()

        def save(e):
            ok, data = call("PUT", f"/daily-log/{day.isoformat()}",
                            {"mood": picked["mood"], "note": note.value or None})
            message("Saved" if ok else data)

        words = {"taken": ("Taken", ft.Colors.GREEN_700), "missed": ("Missed", ft.Colors.RED),
                 "due": ("Not taken yet", ft.Colors.ORANGE), "upcoming": ("Later", None)}
        rows = []
        for r in log["reminders"]:
            text, color = words[r["status"]]
            rows.append(ft.ListTile(title=ft.Text(f"{r['time'][:5]}  {r['name']}"),
                                    trailing=ft.Text(text, color=color)))
        if not rows:
            rows.append(ft.Text("No reminders on this day."))

        one_day = timedelta(days=1)
        show(
            "Daily log",
            # Arrows to move to the day before or after.
            ft.Row([
                ft.IconButton(ft.Icons.CHEVRON_LEFT, on_click=lambda e: show_daily_log(day - one_day)),
                ft.Text(day.strftime("%A, %d %B %Y"), size=18, weight=ft.FontWeight.BOLD),
                ft.IconButton(ft.Icons.CHEVRON_RIGHT, on_click=lambda e: show_daily_log(day + one_day)),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            ft.Text("How do you feel?"), moods, note,
            ft.Button("Save", on_click=save),
            ft.Text(f"Taken {log['taken']} · Missed {log['missed']}", size=16,
                    weight=ft.FontWeight.BOLD),
            *rows,
        )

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

    screens = [show_home, show_reminders, show_scan, show_history, logout]

    # The middle Scan button is a round colored circle, so it stands out.
    scan_button = ft.Container(
        ft.Icon(ft.Icons.NFC, color=ft.Colors.WHITE),
        bgcolor=COLORS["accent"], border_radius=14, padding=8,
    )
    nav = ft.NavigationBar(
        destinations=[
            ft.NavigationBarDestination(icon=ft.Icons.HOME_OUTLINED, label="Home"),
            ft.NavigationBarDestination(icon=ft.Icons.ALARM, label="Reminders"),
            ft.NavigationBarDestination(icon=scan_button, label="Scan"),
            ft.NavigationBarDestination(icon=ft.Icons.HISTORY, label="History"),
            ft.NavigationBarDestination(icon=ft.Icons.LOGOUT, label="Log out"),
        ],
        on_change=lambda e: screens[e.control.selected_index](),
    )

    # When the browser tab closes, stop checking reminders, so it doesn't run forever.
    page.on_disconnect = lambda e: state.update(online=False)
    page.on_connect = lambda e: state.update(online=True)
    page.on_close = lambda e: state.update(closed=True)

    page.run_task(reminder_loop)
    show_login()


if __name__ == "__main__":  # not when web.py imports this file
    ft.run(main, assets_dir="assets")  # the pictures, in app/assets
