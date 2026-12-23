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
# Two color sets. Pick one in .env with APP_THEME=navy or APP_THEME=sky.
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
COLORS = THEMES[os.environ.get("APP_THEME", "navy")]

# Warnings keep their own colors in every theme, so they always stand out.
RED, ORANGE, GREEN = ft.Colors.RED_700, ft.Colors.ORANGE_900, ft.Colors.GREEN_700
SEVERITY_COLORS = {"high": RED, "medium": ORANGE, "low": ft.Colors.AMBER_900}

# From this window width we show the computer design: a menu on top, more columns.
WIDE = 1000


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
        # The look of every ft.Button and ft.OutlinedButton in the app.
        button_theme=ft.ButtonTheme(style=ft.ButtonStyle(
            bgcolor=COLORS["accent"], color=ft.Colors.WHITE, icon_color=ft.Colors.WHITE,
            shape=ft.RoundedRectangleBorder(radius=12),
            padding=ft.Padding.symmetric(horizontal=18, vertical=20),
        )),
        outlined_button_theme=ft.OutlinedButtonTheme(style=ft.ButtonStyle(
            color=COLORS["text"], shape=ft.RoundedRectangleBorder(radius=12),
            padding=ft.Padding.symmetric(horizontal=18, vertical=20),
        )),
    )


def main(page: ft.Page):
    page.title = "Trufati"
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
        # A small dark box at the bottom of the page.
        page.show_dialog(ft.SnackBar(
            ft.Text(text), behavior=ft.SnackBarBehavior.FLOATING,
            width=min(420, (page.width or 420) - 30),
            shape=ft.RoundedRectangleBorder(radius=12),
        ))

    def nice_date(text):
        # "2027-05-31" -> "31 May 2027"
        return f"{datetime.fromisoformat(text):%d %b %Y}"

    def nice_time(text):
        # The server saves times in UTC. Show them in the user's time zone.
        return f"{datetime.fromisoformat(text).astimezone(zone):%d %b %Y, %H:%M}"

    # ---------- Building blocks: every screen is made of these ----------

    def text_field(label, icon=None, **more):
        return ft.TextField(label=label, prefix_icon=icon, border_radius=12, filled=True,
                            fill_color=ft.Colors.WHITE,
                            border_color=ft.Colors.with_opacity(0.4, COLORS["icon"]), **more)

    def logo():
        return ft.Row([ft.Image(src="logo.svg", width=40, height=40),
                       ft.Text("Trufati", size=24, weight=ft.FontWeight.BOLD,
                               color=COLORS["header_text"])], tight=True)

    def badge(icon, color):
        # An icon on a soft square of the same color.
        return ft.Container(ft.Icon(icon, color=color, size=24), padding=10, border_radius=12,
                            bgcolor=ft.Colors.with_opacity(0.12, color))

    def chip(text, color):
        # A small colored label, like "Expires 31 May 2027".
        return ft.Container(ft.Text(text, size=13, color=color, weight=ft.FontWeight.W_600),
                            padding=ft.Padding.symmetric(horizontal=10, vertical=5),
                            border_radius=20, bgcolor=ft.Colors.with_opacity(0.1, color))

    def heading(text):
        return ft.Text(text, size=18, weight=ft.FontWeight.BOLD, color=COLORS["text"])

    def soft_text(text):
        return ft.Text(text, size=14, color=COLORS["icon"])

    def item(icon, title, text="", action=None, color=COLORS["icon"], more=()):
        # One white card in a list: an icon, a title, a small text, and maybe a button
        # on the right. "more" is a list of controls to put under the text.
        words = [ft.Text(title, size=16, weight=ft.FontWeight.W_600, color=COLORS["text"])]
        if text:
            words.append(soft_text(text))
        row = [badge(icon, color), ft.Column(words, spacing=2, expand=True)]
        if action:
            row.append(action)
        return ft.Container(ft.Column([ft.Row(row, spacing=14), *more], spacing=12),
                            bgcolor=ft.Colors.WHITE, border_radius=14, padding=14)

    def empty(icon, text):
        # What a list shows when there is nothing in it.
        return ft.Container(
            ft.Column([badge(icon, COLORS["icon"]),
                       ft.Text(text, size=15, color=COLORS["icon"],
                               text_align=ft.TextAlign.CENTER)],
                      horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=12),
            padding=24, alignment=ft.Alignment.CENTER,
        )

    def panel(*controls):
        # A rounded off-white box. Every screen puts its content in one or more.
        return ft.Container(
            ft.Column(list(controls), spacing=12,
                      horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
            bgcolor=COLORS["panel"], border_radius=20, padding=20, shadow=soft_shadow(),
        )

    def show(screen_title, *controls, menu="My meds"):
        """Show one screen: a title, then a box with the content."""
        show_boxes(screen_title, panel(*controls), menu=menu)

    def show_boxes(screen_title, *boxes, menu):
        """Show one screen with a few boxes under the title."""
        title = ft.Text(screen_title, size=30, weight=ft.FontWeight.BOLD,
                        color=COLORS["header_text"])
        show_page([title, *boxes], menu, max_width=720)

    def top_menu(selected):
        # The menu on top of the page, only on a computer.
        def link(label, on_click):
            background = ft.Colors.with_opacity(0.15, ft.Colors.WHITE)
            return ft.TextButton(label, on_click=lambda e: on_click(), style=ft.ButtonStyle(
                color=COLORS["header_text"] if label == selected else COLORS["header_soft"],
                bgcolor=background if label == selected else None,
                shape=ft.RoundedRectangleBorder(radius=10)))

        links = [link("Home", go_home), link("My meds", show_my_meds),
                 link("Reminders", show_reminders), link("Scan", show_scan),
                 link("Alerts", show_alerts), link("Shopping", show_shopping),
                 link("Daily log", show_daily_log), link("History", show_history),
                 link("Log out", logout)]
        return ft.Row([logo(), ft.Row(links, spacing=2)],
                      alignment=ft.MainAxisAlignment.SPACE_BETWEEN)

    def show_page(controls, menu, max_width):
        """Clear the page and show these controls in the middle, not wider than max_width."""
        top = ft.Container(top_menu(menu), padding=ft.Padding.only(bottom=12))
        content = ft.Container(ft.Column(controls, spacing=18,
                                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH))
        # Which button of the bottom bar is highlighted (the bar is for phones).
        nav.selected_index = {"Reminders": 1, "Scan": 2, "History": 3}.get(menu, 0)

        def fit():
            # A computer gets the menu on top, a phone gets the bar at the bottom.
            space = (page.width or 400) - 40
            wide = space + 40 >= WIDE
            top.visible = wide
            top.width = min(space, 1120)
            content.width = min(space, max_width)
            page.navigation_bar = None if wide else nav

        def on_resize(e):
            fit()
            page.update()

        fit()
        page.on_resize = on_resize
        page.controls.clear()
        page.add(ft.Row([top], alignment=ft.MainAxisAlignment.CENTER),
                 ft.Row([content], alignment=ft.MainAxisAlignment.CENTER))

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
            return text_field(label, icon, autofill_hints=hint,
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
            question.value = "Already have an account?" if signup else "New to Trufati?"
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
            if form["signup"] and len(password.value) < 8:
                return show_error("The password needs at least 8 characters")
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
            go_home()

        picture = ft.Image(src="hero.svg", height=270, fit=ft.BoxFit.CONTAIN,
                           semantics_label="A medicine bottle being scanned by a phone")
        features = ft.Column([
            feature(ft.Icons.NFC, "Scan to add",
                    "The tag on the bottle fills in the medicine and its expiry date."),
            feature(ft.Icons.ALARM, "Reminders",
                    "A pop-up when it is time for a dose, while Trufati is open."),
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
            ft.TextButton("See the code on GitHub", url="https://github.com/idan100m/trufati",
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
                body = [logo(), ft.Row([left, form_box], spacing=60), footer]
            else:
                # Phone: everything in one column, with the form near the top.
                form_box.width = None
                body = [logo(), *intro(30), form_box, picture, features, footer]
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

    def greeting():
        hour = now().hour
        if hour < 12:
            return "GOOD MORNING,"
        if hour < 18:
            return "GOOD AFTERNOON,"
        return "GOOD EVENING,"

    def reminder_card(r):
        # One small card in the "Today" strip.
        words = {"taken": ("Taken", GREEN), "due": ("Due now", COLORS["accent"]),
                 "upcoming": ("Later today", COLORS["icon"])}
        text, color = words[r["status"]]
        card = item(ft.Icons.ALARM, r["name"], f"{r['time'][:5]} · {text}", color=color)
        card.width = 250
        return card

    def tile(icon, label, text, on_click):
        # One big button in the home grid: 2 in a row on a phone, 3 on a computer.
        return ft.Container(
            ft.Column([
                badge(icon, COLORS["accent"]),
                ft.Text(label, size=18, weight=ft.FontWeight.BOLD, color=COLORS["text"]),
                soft_text(text),
            ], spacing=8),
            bgcolor=COLORS["panel"], border_radius=20, height=160, padding=18,
            shadow=soft_shadow(), on_click=lambda e: on_click(), col={"xs": 6, "md": 4},
        )

    def go_home():
        ok, today = call("GET", f"/reminders/today?tz={timezone}")
        if not state["token"]:  # the login ended, and the login page is already open
            return
        if not ok:
            today = []

        search = ft.TextField(
            hint_text="Search a medicine, like Acamol",
            prefix_icon=ft.Icon(ft.Icons.SEARCH, color=COLORS["header_soft"]),
            border_radius=14, filled=True,
            fill_color=ft.Colors.with_opacity(0.15, ft.Colors.WHITE),
            border_color=ft.Colors.TRANSPARENT, color=COLORS["header_text"],
            hint_style=ft.TextStyle(color=COLORS["header_soft"]),
            on_submit=lambda e: show_find(e.control.value),
        )
        if today:
            strip = ft.Row([reminder_card(r) for r in today], scroll=ft.ScrollMode.AUTO)
        else:
            strip = ft.Text("No reminders today.", color=COLORS["header_soft"])

        show_page([
            ft.Column([
                ft.Text(greeting(), size=14, color=COLORS["header_soft"],
                        weight=ft.FontWeight.W_500),
                ft.Text(state["name"], size=32, weight=ft.FontWeight.BOLD,
                        color=COLORS["header_text"]),
            ], spacing=2),
            search,
            ft.Text("Today", size=18, weight=ft.FontWeight.BOLD, color=COLORS["header_text"]),
            strip,
            ft.ResponsiveRow([
                tile(ft.Icons.MEDICATION_OUTLINED, "My meds", "What you take", show_my_meds),
                tile(ft.Icons.NFC, "Scan", "Add from a tag", show_scan),
                tile(ft.Icons.WARNING_AMBER_ROUNDED, "Alerts", "Expiry and mixes", show_alerts),
                tile(ft.Icons.SHOPPING_CART_OUTLINED, "Shopping", "What to buy", show_shopping),
                tile(ft.Icons.ALARM, "Reminders", "When to take it", show_reminders),
                tile(ft.Icons.EVENT_NOTE_OUTLINED, "Daily log", "How you feel", show_daily_log),
            ], spacing=14, run_spacing=14),
        ], menu="Home", max_width=1120)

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

        def expiry_color(expiry_date):
            days_left = (datetime.fromisoformat(expiry_date).date() - now().date()).days
            return RED if days_left < 0 else ORANGE if days_left <= 30 else COLORS["icon"]

        cards = []
        for med in meds:
            last = nice_time(med["last_taken"]) if med["last_taken"] else "never"
            chips = [chip(f"Expires {nice_date(med['expiry_date'])}",
                          expiry_color(med["expiry_date"]))]
            if med["dose"]:
                chips.append(chip(f"My dose: {med['dose']}", COLORS["icon"]))
            chips.append(chip(f"Last taken: {last}", COLORS["icon"]))
            pills = "" if med["pills_left"] is None else str(med["pills_left"])
            pills_field = text_field("Pills left", value=pills, width=95, dense=True)
            cards.append(item(
                ft.Icons.MEDICATION_OUTLINED, f"{med['name']} {med['strength'] or ''}",
                med["instructions"] or "", more=[
                    ft.Row(chips, wrap=True, spacing=8, run_spacing=8),
                    ft.Row([
                        ft.Button("I took it", icon=ft.Icons.CHECK,
                                  on_click=lambda e, i=med["id"]: take(i)),
                        ft.Row([
                            pills_field,
                            ft.TextButton("Save", on_click=lambda e, i=med["id"], f=pills_field:
                                          set_pills(i, f)),
                        ], tight=True, spacing=0),
                    ], wrap=True, alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ]))
        if not cards:
            cards.append(empty(ft.Icons.MEDICATION_OUTLINED,
                               "Your list is empty. Search for a medicine or scan a tag to add one."))
        show("My medicines",
             ft.Button("Find a medicine", icon=ft.Icons.SEARCH, on_click=lambda e: show_find()),
             *cards)

    # ---------- Find a medicine ----------

    def show_find(search_text=""):
        # quote: make the text safe inside an address (spaces, Hebrew letters, "&").
        ok, drugs = call("GET", f"/drugs?search={quote(search_text)}")
        if not ok:
            return message(drugs)
        search = text_field("Medicine name", ft.Icons.SEARCH, value=search_text, expand=True,
                            on_submit=lambda e: show_find(e.control.value))
        rows = [ft.Row([search, ft.Button("Search", on_click=lambda e: show_find(search.value))])]
        for drug in drugs:
            names = f"Also called: {', '.join(drug['other_names'])}\n" if drug["other_names"] else ""
            rows.append(item(
                ft.Icons.MEDICATION_OUTLINED, f"{drug['name']} {drug['strength'] or ''}",
                f"{names}{drug['instructions'] or ''}",
                ft.Button("Add", on_click=lambda e, d=drug: show_add_found(d)),
            ))
        if not drugs:
            rows.append(empty(ft.Icons.SEARCH_OFF,
                              "No medicine with that name. Check the spelling, "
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
        expiry = text_field("Expiry date", read_only=True,
                            helper="Only a month on the box? Pick its last day.",
                            suffix_icon=ft.Icons.CALENDAR_MONTH,
                            on_click=lambda e: page.show_dialog(calendar))
        dose = text_field("My dose (optional)")
        pills = text_field("Pills in the box (optional)")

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

        show(f"Add {drug['name']}", soft_text(drug["instructions"] or ""), expiry, dose, pills,
             ft.Row([ft.Button("Add to my list", on_click=do_add),
                     ft.OutlinedButton("Back", on_click=lambda e: show_find(drug["name"]))]))

    # ---------- Scan a tag ----------

    def show_scan():
        code = text_field("Tag code", ft.Icons.NFC, hint_text="NFC-001", expand=True,
                          on_submit=lambda e: do_scan(e))
        result = ft.Column(spacing=12, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

        def do_scan(e):
            ok, data = call("GET", f"/scan/{quote(code.value.strip(), safe='')}")
            result.controls.clear()
            if not ok:
                message(data)
                return page.update()
            bottle = data["bottle"]  # the drug info + this bottle's expiry date
            result.controls.append(item(
                ft.Icons.MEDICATION_OUTLINED, f"{bottle['name']} {bottle['strength'] or ''}",
                bottle["instructions"] or "",
                more=[ft.Row([chip(f"Expires {nice_date(bottle['expiry_date'])}",
                                   COLORS["icon"])])]))
            # V2: warn if this drug is risky with a drug already in my list.
            for w in data["warnings"]:
                result.controls.append(
                    warning_card(w["severity"], f"Risky with {w['with_drug']}", w["message"]))
            if data["my_medication_id"] is None:
                dose = text_field("My dose (optional)")
                pills = text_field("Pills in the bottle (optional)")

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

                result.controls += [soft_text("This bottle is already in your list."),
                                    ft.OutlinedButton("Remove from my list",
                                                      on_click=do_remove)]
            page.update()

        show("Scan a tag",
             soft_text("Type the code of the tag on the medicine bottle."),
             ft.Row([code, ft.Button("Scan", on_click=do_scan)]), result, menu="Scan")

    # ---------- Alerts ----------

    def warning_card(severity, title, text):
        color = SEVERITY_COLORS.get(severity, ORANGE)
        return item(ft.Icons.WARNING_AMBER_ROUNDED, title, text, color=color,
                    more=[ft.Row([chip(f"{severity.capitalize()} risk", color)])])

    def show_alerts():
        ok, alerts = call("GET", "/alerts/expiry")
        if not ok:
            return message(alerts)
        ok, mixes = call("GET", "/alerts/interactions")
        if not ok:
            return message(mixes)
        # V2: risky mixes first, they matter more than expiry dates.
        rows = [warning_card(m["severity"], f"{m['drug_a']} + {m['drug_b']}", m["message"])
                for m in mixes]
        for a in alerts:
            if a["expired"]:
                text, color = f"Expired on {nice_date(a['expiry_date'])}", RED
            else:
                text, color = f"Expires in {a['days_left']} days", ORANGE
            rows.append(item(ft.Icons.EVENT_BUSY, a["name"], text, color=color))
        if not rows:
            rows.append(empty(ft.Icons.CHECK_CIRCLE_OUTLINE,
                              "No risky mixes found, and nothing expires soon."))
        # The search has many drugs, but we know only a few risky pairs. Say so,
        # so that nobody thinks "no warning" means "safe".
        rows.append(soft_text("Trufati knows only a few risky mixes. "
                              "Always ask a doctor or pharmacist."))
        show("Alerts", *rows, menu="Alerts")

    # ---------- Shopping list (V2) ----------

    def show_shopping():
        ok, items = call("GET", "/shopping-list")
        if not ok:
            return message(items)
        new_item = text_field("Add something to buy", expand=True,
                              on_submit=lambda e: do_add(e))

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
                rows.append(item(ft.Icons.MEDICATION_OUTLINED, it["item"], it["reason"],
                                 color=ORANGE))
            else:
                rows.append(item(
                    ft.Icons.SHOPPING_BAG_OUTLINED, it["item"],
                    action=ft.OutlinedButton("Bought",
                                             on_click=lambda e, i=it["id"]: bought(i)),
                ))
        if not rows:
            rows.append(empty(ft.Icons.SHOPPING_CART_OUTLINED, "Nothing to buy."))
        show("Shopping list", ft.Row([new_item, ft.Button("Add", on_click=do_add)]), *rows,
             menu="Shopping")

    # ---------- Reminders (V2) ----------

    DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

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
        today_rows = [heading("Today")]
        for r in today:
            color = COLORS["icon"]
            if r["status"] == "taken":
                status, color = chip("Taken", GREEN), GREEN
            elif r["status"] == "due":
                status = ft.Button("I took it",
                                   on_click=lambda e, m=r["my_medication_id"]: take(m))
            else:
                status = chip("Later today", COLORS["icon"])
            today_rows.append(item(ft.Icons.ALARM, r["name"], r["time"][:5], status, color))
        if not today:
            today_rows.append(empty(ft.Icons.ALARM, "No reminders today."))

        # All my reminders, with a delete button.
        all_rows = [heading("All reminders")]
        for r in reminders:
            days = "Every day" if len(r["days"]) == 7 else ", ".join(DAY_NAMES[d] for d in r["days"])
            all_rows.append(item(
                ft.Icons.REPEAT, r["name"], f"{r['time'][:5]} · {days}",
                ft.IconButton(ft.Icons.DELETE_OUTLINE, tooltip="Delete",
                              on_click=lambda e, i=r["id"]: remove(i)),
            ))

        # Add a new reminder: pick a drug, type a time. It repeats every day.
        drug = ft.Dropdown(
            label="Medicine", border_radius=12, filled=True, fill_color=ft.Colors.WHITE,
            border_color=ft.Colors.with_opacity(0.4, COLORS["icon"]),
            expand=True,
            options=[ft.DropdownOption(key=str(m["id"]), text=m["name"]) for m in meds])
        at = text_field("Time, like 08:00", ft.Icons.SCHEDULE)

        def do_add(e):
            if not drug.value:
                return message("Pick a medicine")
            ok, data = call("POST", "/reminders",
                            {"my_medication_id": int(drug.value), "time": at.value.strip()})
            if not ok:
                return message(data)
            message("Reminder saved")
            show_reminders()

        boxes = [panel(*today_rows)]
        if reminders:
            boxes.append(panel(*all_rows))
        boxes.append(panel(heading("New reminder"), ft.Row([drug]), at,
                           ft.Button("Add reminder", on_click=do_add)))
        show_boxes("Reminders", *boxes, menu="Reminders")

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
        note = text_field("Write a note about your day", value=log["note"] or "",
                          multiline=True, min_lines=3)

        def mood_button(number):
            selected = picked["mood"] == number
            return ft.IconButton(
                MOOD_ICONS[number - 1], icon_size=36,
                icon_color=COLORS["accent"] if selected else COLORS["icon"],
                bgcolor=ft.Colors.with_opacity(0.12, COLORS["accent"]) if selected else None,
                on_click=lambda e: pick(number),
            )

        moods = ft.Row([mood_button(n) for n in range(1, 6)], spacing=4,
                       alignment=ft.MainAxisAlignment.CENTER)

        def pick(number):
            picked["mood"] = number
            moods.controls = [mood_button(n) for n in range(1, 6)]
            page.update()

        def save(e):
            ok, data = call("PUT", f"/daily-log/{day.isoformat()}",
                            {"mood": picked["mood"], "note": note.value or None})
            message("Saved" if ok else data)

        words = {"taken": ("Taken", GREEN), "missed": ("Missed", RED),
                 "due": ("Not taken yet", ORANGE), "upcoming": ("Later", COLORS["icon"])}
        rows = []
        for r in log["reminders"]:
            text, color = words[r["status"]]
            rows.append(item(ft.Icons.ALARM, r["name"], r["time"][:5], chip(text, color), color))
        if not rows:
            rows.append(empty(ft.Icons.ALARM, "No reminders on this day."))

        one_day = timedelta(days=1)
        # Arrows to move to the day before or after.
        day_row = ft.Row([
            ft.IconButton(ft.Icons.CHEVRON_LEFT, tooltip="The day before",
                          on_click=lambda e: show_daily_log(day - one_day)),
            heading(f"{day:%a, %d %b %Y}"),
            ft.IconButton(ft.Icons.CHEVRON_RIGHT, tooltip="The day after",
                          on_click=lambda e: show_daily_log(day + one_day)),
        ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)
        show_boxes(
            "Daily log",
            panel(day_row,
                  ft.Text("How do you feel?", size=16, text_align=ft.TextAlign.CENTER),
                  moods, note, ft.Button("Save", on_click=save)),
            panel(heading("Reminders on this day"),
                  ft.Row([chip(f"Taken {log['taken']}", GREEN), chip(f"Missed {log['missed']}", RED)]),
                  *rows),
            menu="Daily log",
        )

    # ---------- History ----------

    def show_history():
        ok, items = call("GET", "/history")
        if not ok:
            return message(items)
        words = {"added": ("Added", ft.Icons.ADD, COLORS["icon"]),
                 "removed": ("Removed", ft.Icons.DELETE_OUTLINE, RED),
                 "took": ("Took", ft.Icons.CHECK, GREEN),
                 "refilled": ("Refilled", ft.Icons.AUTORENEW, COLORS["icon"])}
        rows = []
        for h in items:
            word, icon, color = words[h["action"]]
            rows.append(item(icon, f"{word} {h['drug_name']}", nice_time(h["created_at"]),
                             color=color))
        if not rows:
            rows.append(empty(ft.Icons.HISTORY, "No actions yet."))
        show("History", *rows, menu="History")

    # ---------- Bottom navigation (after login, on a phone) ----------

    def logout():
        state["token"] = None
        show_login()

    screens = [go_home, show_reminders, show_scan, show_history, logout]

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
