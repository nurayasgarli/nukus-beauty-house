import hashlib
import re
import sqlite3
from datetime import datetime, timedelta, time
import streamlit as st

DB_PATH = "GuzellikSalonu.db"

ADMIN_EMAIL = "admin@nukus.az"
ADMIN_PASS_HASH = hashlib.sha256("Nukus2026".encode("utf-8")).hexdigest()


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.row_factory = sqlite3.Row
    return conn


def verify_password(password: str) -> bool:
    return hashlib.sha256(password.encode("utf-8")).hexdigest() == ADMIN_PASS_HASH


def normalize_dt(val: str) -> str:
    val = (val or "").strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(val, fmt).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            continue
    return val


def format_notif_status(status: str) -> str:
    mapping = {
        "Gonderildi": "Gönderildi",
        "Kabul Edildi": "Kabul Edildi",
        "Reddedildi": "Reddedildi",
    }
    return mapping.get(status, status)


def service_category(name: str) -> str:
    n = name.lower()
    if any(k in n for k in ("saç", "fön", "balayage", "keratin", "gelin")):
        return "Saç & Gelin"
    if any(k in n for k in ("manikür", "pedikür", "oje")):
        return "Tırnak Bakımı"
    if any(k in n for k in ("cilt",)):
        return "Cilt & Estetik"
    return "Kaş, Kirpik & Makyaj"


def ensure_tables_and_services(conn: sqlite3.Connection):
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS RandevuBildirimleri (
            BildirimID INTEGER PRIMARY KEY AUTOINCREMENT,
            RandevuID INTEGER,
            MusteriID INTEGER NOT NULL,
            Mesaj TEXT NOT NULL,
            OnerilenSaat TEXT,
            Durum TEXT NOT NULL DEFAULT 'Gonderildi',
            YaradilmaTarihi TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (RandevuID) REFERENCES Randevular(RandevuID),
            FOREIGN KEY (MusteriID) REFERENCES Musteriler(MusteriID)
        )
        """
    )

    services = [
        ("Saç Kesimi", 45, 1600),
        ("Fön & Şekillendirme", 30, 700),
        ("Manikür", 45, 1600),
        ("Pedikür", 60, 2200),
        ("Kalıcı Oje", 45, 1800),
        ("Saç Boyama (Dip / Tek Renk)", 90, 3200),
        ("Balayage / Röfle", 150, 10000),
        ("Keratin Bakımı", 120, 6000),
        ("Cilt Bakımı (Klasik / Derin)", 60, 4400),
        ("Kaş Tasarımı & Laminasyon", 40, 1800),
        ("Kirpik Lifting", 60, 1800),
        ("Özel Gün Makyajı", 60, 5000),
        ("Gelin Makyajı & Saç", 150, 20000),
    ]
    for name, dur, price in services:
        conn.execute(
            """
            INSERT INTO Hizmetler (HizmetAdi, SureDakika, Fiyat)
            VALUES (?, ?, ?)
            ON CONFLICT(HizmetAdi) DO UPDATE SET
                SureDakika = excluded.SureDakika,
                Fiyat = excluded.Fiyat
            """,
            (name, dur, price),
        )

    staff_list = [
        (1, "Elif", "Demir", "Saç & Renklendirme", "05553334455"),
        (2, "Merve", "Çelik", "Tırnak & El-Ayak Bakımı", "05554445566"),
        (3, "Selin", "Yılmaz", "Saç & Renklendirme", "05553334457"),
        (4, "Deniz", "Kaya", "Tırnak & El-Ayak Bakımı", "05554445568"),
        (5, "Zeynep", "Arslan", "Cilt Bakımı & Estetik", "05553334459"),
        (6, "İrem", "Şahin", "Cilt Bakımı & Estetik", "05554445570"),
        (7, "Buse", "Aydın", "Kaş, Kirpik & Makyaj", "05553334471"),
        (8, "Melis", "Koç", "Kaş, Kirpik & Makyaj", "05554445572"),
    ]
    for pid, ad, soyad, alan, tel in staff_list:
        conn.execute(
            """
            INSERT OR IGNORE INTO Personel (PersonelID, Ad, Soyad, UzmanlikAlani, Telefon, AktifMi)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (pid, ad, soyad, alan, tel),
        )
        conn.execute(
            """
            UPDATE Personel
            SET UzmanlikAlani = ?, AktifMi = 1
            WHERE PersonelID = ?
            """,
            (alan, pid),
        )

    conn.commit()


def build_day_slots(
    conn: sqlite3.Connection,
    personel_id: int,
    selected_date,
    duration_min: int,
    current_musteri_id: int | None = None,
):
    day_start = datetime.combine(selected_date, time(9, 0))
    day_end = datetime.combine(selected_date, time(20, 0))
    dur = timedelta(minutes=duration_min)
    date_prefix = selected_date.strftime("%Y-%m-%d")

    # Sadece onaylanmış / tamamlanmış randevular takvimi doldurur
    existing = conn.execute(
        """
        SELECT r.RandevuID, r.MusteriID, r.BaslangicZamani, r.BitisZamani, r.Durum,
               h.HizmetAdi, m.Ad || ' ' || m.Soyad AS MusteriAd
        FROM Randevular r
        JOIN Hizmetler h ON r.HizmetID = h.HizmetID
        JOIN Musteriler m ON r.MusteriID = m.MusteriID
        WHERE r.PersonelID = ?
          AND r.Durum IN ('Onaylandi', 'Tamamlandi')
          AND substr(r.BaslangicZamani, 1, 10) = ?
        ORDER BY r.BaslangicZamani
        """,
        (personel_id, date_prefix),
    ).fetchall()

    parsed_existing = []
    for ex in existing:
        b_str = normalize_dt(ex["BaslangicZamani"])
        e_str = normalize_dt(ex["BitisZamani"])
        is_own = current_musteri_id is not None and ex["MusteriID"] == current_musteri_id
        parsed_existing.append(
            {
                "RandevuID": ex["RandevuID"],
                "MusteriID": ex["MusteriID"],
                "IsOwn": is_own,
                "BaslangicZamani": b_str,
                "BitisZamani": e_str,
                "Durum": ex["Durum"],
                "HizmetAdi": ex["HizmetAdi"],
                "MusteriAd": ex["MusteriAd"],
                "start_dt": datetime.strptime(b_str, "%Y-%m-%d %H:%M"),
                "end_dt": datetime.strptime(e_str, "%Y-%m-%d %H:%M"),
            }
        )

    slots = []
    cur = day_start
    while cur + dur <= day_end:
        slot_end = cur + dur
        s_str = cur.strftime("%Y-%m-%d %H:%M")
        e_str = slot_end.strftime("%Y-%m-%d %H:%M")
        hhmm = f"{cur.strftime('%H:%M')} – {slot_end.strftime('%H:%M')}"

        overlapping = [
            ex for ex in parsed_existing if cur < ex["end_dt"] and slot_end > ex["start_dt"]
        ]

        if overlapping:
            own_hits = [o for o in overlapping if o["IsOwn"]]
            other_hits = [o for o in overlapping if not o["IsOwn"]]
            if own_hits and not other_hits:
                labels = ", ".join(
                    f"{o['BaslangicZamani'][11:16]}–{o['BitisZamani'][11:16]} ({o['HizmetAdi']})"
                    for o in own_hits
                )
                slots.append(
                    {
                        "slot_str": hhmm,
                        "start_str": s_str,
                        "end_str": e_str,
                        "status": "Onaylı Randevunuz",
                        "detail": f"Kendi onaylı randevunuz: {labels}",
                        "available": False,
                        "is_own": True,
                    }
                )
            else:
                labels = ", ".join(
                    f"{o['BaslangicZamani'][11:16]}–{o['BitisZamani'][11:16]} ({o['HizmetAdi']}, {o['Durum']})"
                    for o in overlapping
                )
                slots.append(
                    {
                        "slot_str": hhmm,
                        "start_str": s_str,
                        "end_str": e_str,
                        "status": "Dolu",
                        "detail": labels,
                        "available": False,
                        "is_own": False,
                    }
                )
        else:
            slots.append(
                {
                    "slot_str": hhmm,
                    "start_str": s_str,
                    "end_str": e_str,
                    "status": "Müsait",
                    "detail": "Uygun",
                    "available": True,
                    "is_own": False,
                }
            )
        cur += timedelta(minutes=30)

    return slots, parsed_existing


def parse_suggested_range(text: str):
    if not text:
        return None
    m = re.search(r"(\d{4}-\d{2}-\d{2})\s+(\d{1,2}:\d{2})\s*[–-]\s*(\d{1,2}:\d{2})", text)
    if not m:
        return None
    day, s_hm, e_hm = m.groups()
    s_dt = datetime.strptime(f"{day} {s_hm.zfill(5)}", "%Y-%m-%d %H:%M")
    e_dt = datetime.strptime(f"{day} {e_hm.zfill(5)}", "%Y-%m-%d %H:%M")
    if e_dt <= s_dt:
        e_dt += timedelta(days=1)
    return s_dt.strftime("%Y-%m-%d %H:%M"), e_dt.strftime("%Y-%m-%d %H:%M")


st.set_page_config(
    page_title="Nukus Beauty House",
    page_icon="✦",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Cinzel:wght@500;600;700&family=Cormorant+Garamond:ital,wght@0,500;0,600;0,700;1,500;1,600&display=swap');

        :root {
            --bordo: #541624;
            --bordo-dark: #340A14;
            --bej: #F5EEE5;
            --bej-card: #FFFDF9;
            --gold: #C9A25B;
            --gold-soft: #F3DFB5;
            --ink: #240D13;
            --muted: #5C3D45;
            --border: rgba(201, 162, 91, 0.55);
        }

        .stApp {
            background:
                radial-gradient(circle at 12% 4%, rgba(201, 162, 91, 0.16), transparent 36%),
                radial-gradient(circle at 90% 10%, rgba(84, 22, 36, 0.08), transparent 42%),
                var(--bej);
            color: var(--ink) !important;
            font-family: 'Cormorant Garamond', Georgia, serif !important;
        }

        h1, h2, h3, h4, .stMarkdown {
            font-family: 'Cormorant Garamond', Georgia, serif !important;
            color: var(--bordo) !important;
        }

        label, .stWidgetLabel, div[data-testid="stWidgetLabel"] p {
            color: var(--bordo-dark) !important;
            font-family: 'Cormorant Garamond', Georgia, serif !important;
            font-size: 1.15rem !important;
            font-weight: 700 !important;
        }

        div[data-baseweb="input"],
        div[data-baseweb="input"] > div,
        div[data-baseweb="select"],
        div[data-baseweb="select"] > div,
        div[data-testid="stDateInput"] input,
        div[data-testid="stTextInput"] input,
        div[data-testid="stNumberInput"] input,
        textarea {
            background-color: #FFFDF9 !important;
            color: #240D13 !important;
            border: 1.5px solid rgba(84, 22, 36, 0.35) !important;
            border-radius: 10px !important;
            -webkit-text-fill-color: #240D13 !important;
        }

        div[data-baseweb="select"] *,
        div[data-baseweb="input"] * {
            color: #240D13 !important;
            -webkit-text-fill-color: #240D13 !important;
        }

        ul[role="listbox"], div[role="listbox"] {
            background-color: #FFFDF9 !important;
            border: 1.5px solid var(--gold) !important;
        }

        li[role="option"] {
            background-color: #FFFDF9 !important;
            color: #240D13 !important;
        }

        li[role="option"]:hover, li[aria-selected="true"] {
            background-color: #541624 !important;
            color: #F3DFB5 !important;
        }

        div[data-testid="stCheckbox"] label span {
            color: #240D13 !important;
            font-weight: 600 !important;
        }

        div[data-baseweb="tab-list"] {
            gap: 10px;
            background: transparent;
            border-bottom: 1px solid var(--border);
            padding-bottom: 10px;
            margin-bottom: 12px;
        }

        button[data-baseweb="tab"] {
            background: var(--bej-card) !important;
            color: var(--bordo) !important;
            border: 1px solid var(--gold) !important;
            border-radius: 12px !important;
            padding: 10px 24px !important;
            font-family: 'Cormorant Garamond', Georgia, serif !important;
            font-size: 1.18rem !important;
            font-weight: 600 !important;
        }

        button[data-baseweb="tab"][aria-selected="true"] {
            background: linear-gradient(135deg, var(--bordo-dark) 0%, var(--bordo) 100%) !important;
            color: var(--gold-soft) !important;
            border: 1px solid var(--gold) !important;
            box-shadow: 0 8px 20px rgba(52, 10, 20, 0.22);
        }

        .hero-box {
            background: linear-gradient(135deg, var(--bordo-dark) 0%, var(--bordo) 58%, #742033 100%);
            border: 1.5px solid var(--gold);
            border-radius: 22px;
            padding: 38px 32px;
            margin-bottom: 22px;
            box-shadow: 0 18px 42px rgba(52, 10, 20, 0.22);
            text-align: center;
        }

        .hero-title {
            font-family: 'Cinzel', 'Cormorant Garamond', Georgia, serif !important;
            color: var(--gold) !important;
            font-size: 3.1rem;
            font-weight: 600;
            letter-spacing: 0.18em;
            line-height: 1.15;
            margin: 0;
            text-transform: uppercase;
        }

        .hero-sub {
            color: #F5EEE5 !important;
            font-size: 1.25rem;
            font-style: italic;
            margin-top: 10px;
        }

        .topbar {
            background: linear-gradient(135deg, var(--bordo-dark) 0%, var(--bordo) 72%);
            border: 1.5px solid var(--gold);
            border-radius: 18px;
            padding: 18px 26px;
            margin-bottom: 18px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 12px;
        }

        .topbar-title {
            font-family: 'Cinzel', 'Cormorant Garamond', Georgia, serif !important;
            color: var(--gold-soft) !important;
            font-size: 1.85rem;
            font-weight: 600;
            letter-spacing: 0.14em;
            text-transform: uppercase;
            margin: 0;
        }

        .topbar-role {
            color: #FFFDF9 !important;
            font-size: 1.08rem;
            border: 1px solid var(--gold);
            padding: 6px 16px;
            border-radius: 999px;
            background: rgba(255, 253, 249, 0.14);
        }

        .kpi-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 12px;
            margin-bottom: 16px;
        }

        .kpi-card {
            background: var(--bej-card);
            border: 1px solid var(--border);
            border-top: 3px solid var(--gold);
            border-radius: 14px;
            padding: 14px 16px;
        }

        .kpi-label {
            color: var(--muted) !important;
            font-size: 0.98rem;
        }

        .kpi-val {
            color: var(--bordo) !important;
            font-size: 1.85rem;
            font-weight: 700;
            line-height: 1.15;
            margin-top: 2px;
        }

        .booked-card {
            background: linear-gradient(135deg, #FBF6EC 0%, #FFFDF9 100%);
            border: 1.5px solid var(--gold);
            border-left: 5px solid var(--bordo);
            border-radius: 14px;
            padding: 14px 18px;
            margin-bottom: 14px;
            color: #240D13 !important;
            font-size: 1.15rem;
        }

        .service-card {
            background: var(--bej-card);
            border: 1px solid var(--border);
            border-left: 4px solid var(--bordo);
            border-radius: 14px;
            padding: 12px 16px;
            margin-bottom: 8px;
        }

        .service-name {
            font-size: 1.22rem;
            font-weight: 700;
            color: var(--bordo) !important;
        }

        .service-price {
            font-size: 1.18rem;
            font-weight: 700;
            color: #8A6220 !important;
        }

        .slot-strip {
            display: flex;
            flex-wrap: wrap;
            gap: 7px;
            margin: 10px 0 16px 0;
        }

        .slot-chip {
            padding: 6px 12px;
            border-radius: 999px;
            font-size: 0.96rem;
            font-weight: 600;
        }

        .slot-free {
            background: #E8F4EC !important;
            color: #164A2D !important;
            border: 1.5px solid #2D7A4E !important;
        }

        .slot-own {
            background: #541624 !important;
            color: #F3DFB5 !important;
            border: 1.5px solid var(--gold) !important;
        }

        .slot-busy {
            background: #F7E3E7 !important;
            color: #6E1428 !important;
            border: 1.5px solid #9E2A43 !important;
        }

        .notif-card {
            background: #FFFDF9 !important;
            border: 1.5px solid var(--gold) !important;
            border-left: 5px solid var(--bordo) !important;
            border-radius: 14px;
            padding: 14px 18px;
            margin-bottom: 10px;
            color: #240D13 !important;
        }

        .notif-card * {
            color: #240D13 !important;
        }

        div[data-testid="stForm"] {
            background: var(--bej-card);
            border: 1px solid var(--border);
            border-radius: 16px;
            padding: 20px 22px;
        }

        .stButton > button, .stFormSubmitButton > button {
            background: linear-gradient(135deg, var(--bordo-dark) 0%, var(--bordo) 100%) !important;
            color: #FFFDF9 !important;
            -webkit-text-fill-color: #FFFDF9 !important;
            border: 1.5px solid var(--gold) !important;
            border-radius: 10px !important;
            font-family: 'Cormorant Garamond', Georgia, serif !important;
            font-size: 1.12rem !important;
            font-weight: 700 !important;
        }

        .stButton > button:hover, .stFormSubmitButton > button:hover {
            background: linear-gradient(135deg, var(--bordo) 0%, #7A2337 100%) !important;
            color: var(--gold-soft) !important;
            -webkit-text-fill-color: var(--gold-soft) !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

conn = get_conn()
ensure_tables_and_services(conn)

if "role" not in st.session_state:
    st.session_state.role = None
    st.session_state.musteri_id = None
    st.session_state.user_name = ""
if "last_booking_msg" not in st.session_state:
    st.session_state.last_booking_msg = ""


def render_entry_screen():
    st.markdown(
        """
        <div class="hero-box">
            <div class="hero-title">Nukus Beauty House</div>
            <div class="hero-sub">Zarafet, özen ve kişisel bakımın adresi</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_client, tab_owner = st.tabs(["Müşteri Girişi", "Salon Sahibi / Resepsiyon Girişi"])

    with tab_client:
        c_left, c_right = st.columns([1.0, 1.15], gap="large")
        with c_left:
            st.markdown("### Misafir / Müşteri Girişi")
            with st.form("client_login_form"):
                ad = st.text_input("Ad", placeholder="Örn: Ayşe")
                soyad = st.text_input("Soyad", placeholder="Örn: Yılmaz")
                telefon = st.text_input("Telefon", placeholder="05559998877")
                email = st.text_input("E-posta", placeholder="ayse@example.com")
                enter_client = st.form_submit_button("Randevu Paneline Geç", use_container_width=True)

            if enter_client:
                if not ad.strip() or not soyad.strip() or not telefon.strip():
                    st.error("Lütfen Ad, Soyad ve Telefon bilgilerini giriniz.")
                else:
                    existing = conn.execute(
                        "SELECT MusteriID, Ad, Soyad FROM Musteriler WHERE Telefon = ?",
                        (telefon.strip(),),
                    ).fetchone()
                    if existing:
                        mid = existing["MusteriID"]
                        full_name = f"{existing['Ad']} {existing['Soyad']}"
                    else:
                        cur = conn.execute(
                            "INSERT INTO Musteriler (Ad, Soyad, Telefon, Email) VALUES (?, ?, ?, ?)",
                            (ad.strip(), soyad.strip(), telefon.strip(), email.strip() or None),
                        )
                        conn.commit()
                        mid = cur.lastrowid
                        full_name = f"{ad.strip()} {soyad.strip()}"

                    st.session_state.role = "client"
                    st.session_state.musteri_id = mid
                    st.session_state.user_name = full_name
                    st.session_state.last_booking_msg = ""
                    st.rerun()

        with c_right:
            st.markdown("### Hizmet Menüsü")
            services = conn.execute(
                "SELECT HizmetAdi, SureDakika, Fiyat FROM Hizmetler ORDER BY Fiyat ASC"
            ).fetchall()
            cats = ["Tümü"] + sorted({service_category(s["HizmetAdi"]) for s in services})
            sec_cat = st.selectbox("Kategori", cats, key="menu_cat")
            filtered = [
                s for s in services if sec_cat == "Tümü" or service_category(s["HizmetAdi"]) == sec_cat
            ]
            for s in filtered:
                st.markdown(
                    f"""
                    <div class="service-card">
                        <div style="display:flex;justify-content:space-between;align-items:center;">
                            <span class="service-name">{s['HizmetAdi']}</span>
                            <span class="service-price">{s['Fiyat']:,.0f} ₺</span>
                        </div>
                        <div style="color:#5C3D45;">{service_category(s['HizmetAdi'])} · {s['SureDakika']} dakika</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    with tab_owner:
        _, center, _ = st.columns([1, 1.25, 1])
        with center:
            st.markdown("### Salon Sahibi / Resepsiyon Girişi")
            with st.form("owner_login_form"):
                owner_email = st.text_input("E-posta", value="admin@nukus.az")
                owner_pass = st.text_input("Şifre", type="password", placeholder="Şifrenizi giriniz")
                enter_owner = st.form_submit_button("Yönetim Paneline Giriş Yap", use_container_width=True)

            if enter_owner:
                if owner_email.strip().lower() == ADMIN_EMAIL and verify_password(owner_pass):
                    st.session_state.role = "owner"
                    st.session_state.user_name = "Salon Sahibi & Resepsiyon"
                    st.rerun()
                else:
                    st.error("E-posta veya şifre hatalı.")


def render_client_panel():
    mid = st.session_state.musteri_id

    if st.session_state.last_booking_msg:
        st.markdown(
            f'<div class="booked-card">✦ <b>Randevunuz onaylandı ve kaydedildi.</b> {st.session_state.last_booking_msg}</div>',
            unsafe_allow_html=True,
        )

    services = conn.execute(
        "SELECT HizmetID, HizmetAdi, SureDakika, Fiyat FROM Hizmetler ORDER BY Fiyat ASC"
    ).fetchall()
    staff = conn.execute(
        "SELECT PersonelID, Ad || ' ' || Soyad AS AdSoyad, UzmanlikAlani FROM Personel WHERE AktifMi = 1 ORDER BY UzmanlikAlani, AdSoyad"
    ).fetchall()

    s_map = {f"{r['HizmetAdi']} — {r['SureDakika']} dk — {r['Fiyat']:,.0f} ₺": r for r in services}
    col_l, col_r = st.columns([1.05, 1.4], gap="large")

    with col_l:
        st.markdown("### Randevu Oluştur ve Onayla")
        sec_hizmet = st.selectbox("Hizmet", list(s_map.keys()), key="cli_srv")
        h_row = s_map[sec_hizmet]
        cat = service_category(h_row["HizmetAdi"])

        only_dept = st.checkbox("Bu alandaki uzmanları önceliklendir", value=True, key="dept_only")
        if only_dept:
            area_map = {
                "Saç & Gelin": "Saç",
                "Tırnak Bakımı": "Tırnak",
                "Cilt & Estetik": "Cilt",
                "Kaş, Kirpik & Makyaj": "Kaş",
            }
            key_word = area_map.get(cat, "")
            matched_staff = [p for p in staff if key_word.lower() in p["UzmanlikAlani"].lower()]
            staff_pool = matched_staff if matched_staff else staff
        else:
            staff_pool = staff

        p_map = {f"{r['AdSoyad']} ({r['UzmanlikAlani']})": r["PersonelID"] for r in staff_pool}
        sec_personel = st.selectbox("Uzman", list(p_map.keys()), key="cli_staff")
        tarih = st.date_input("Tarih", value=datetime(2026, 12, 29).date(), key="cli_date")

        pid = p_map[sec_personel]
        duration_min = int(h_row["SureDakika"])
        slots, existing_day = build_day_slots(conn, pid, tarih, duration_min, current_musteri_id=mid)

        only_free = st.checkbox("Sadece müsait saatleri göster", value=True, key="only_free_cb")
        shown_slots = [s for s in slots if s["available"]] if only_free else slots

        if not shown_slots:
            st.info("Bu gün ve süre için boş saat bulunmuyor. Başka tarih veya uzman seçebilirsiniz.")
        else:
            def _slot_label(i):
                s = shown_slots[i]
                if s["is_own"]:
                    tag = "ONAYLI RANDEVUNUZ"
                elif s["available"]:
                    tag = "MÜSAİT"
                else:
                    tag = "DOLU"
                return f"{s['slot_str']}  |  {tag}"

            selected_idx = st.selectbox(
                "Saat",
                range(len(shown_slots)),
                format_func=_slot_label,
                key="cli_slot_idx",
            )
            chosen_slot = shown_slots[selected_idx]

            if chosen_slot["is_own"]:
                st.info("Bu saat diliminde onaylı randevunuz bulunuyor.")
            elif not chosen_slot["available"]:
                st.warning(f"Seçtiğiniz saatte çakışma var: {chosen_slot['detail']}")

            onay_kutusu = st.checkbox("Randevu saatini ve ücretini onaylıyorum", value=False, key="cli_confirm_cb")

            if st.button("Randevuyu Onayla ve Oluştur", use_container_width=True):
                if not onay_kutusu:
                    st.error("Randevunun listeye eklenmesi için lütfen onay kutusunu işaretleyin.")
                else:
                    try:
                        conn.execute(
                            """
                            INSERT INTO Randevular (MusteriID, PersonelID, HizmetID, BaslangicZamani, BitisZamani, Durum)
                            VALUES (?, ?, ?, ?, ?, 'Onaylandi')
                            """,
                            (mid, pid, h_row["HizmetID"], chosen_slot["start_str"], chosen_slot["end_str"]),
                        )
                        conn.commit()
                        st.session_state.last_booking_msg = (
                            f"{h_row['HizmetAdi']} · {chosen_slot['start_str']} – {chosen_slot['end_str']} ({h_row['Fiyat']:,.0f} ₺)"
                        )
                        st.rerun()
                    except sqlite3.IntegrityError as e:
                        st.error(f"Çakışma engellendi: {e}")

    with col_r:
        st.markdown(f"### {tarih.strftime('%d.%m.%Y')} Onaylı Günlük Takvim")

        chips_html = "".join(
            f'<span class="slot-chip {"slot-own" if s["is_own"] else ("slot-free" if s["available"] else "slot-busy")}">'
            f'{s["slot_str"][:5]} · {"Siz" if s["is_own"] else ("Boş" if s["available"] else "Dolu")}</span>'
            for s in slots
        )
        st.markdown(f'<div class="slot-strip">{chips_html}</div>', unsafe_allow_html=True)

        if existing_day:
            day_summary = [
                {
                    "Saat": f"{e['BaslangicZamani'][11:16]} – {e['BitisZamani'][11:16]}",
                    "Kayıt": "Onaylı Randevunuz" if e["IsOwn"] else "Salon Kaydı",
                    "Hizmet": e["HizmetAdi"],
                    "Durum": e["Durum"],
                }
                for e in existing_day
            ]
            st.dataframe(day_summary, use_container_width=True, hide_index=True)
        else:
            st.success("Seçili gün için onaylı randevu bulunmuyor — tüm saatler müsaittir.")

        st.markdown("### Salondan Gelen Bildirimler")
        notifs = conn.execute(
            """
            SELECT BildirimID, RandevuID, Mesaj, OnerilenSaat, Durum, YaradilmaTarihi
            FROM RandevuBildirimleri
            WHERE MusteriID = ?
            ORDER BY BildirimID DESC
            """,
            (mid,),
        ).fetchall()
        if notifs:
            for n in notifs:
                durum_tr = format_notif_status(n["Durum"])
                st.markdown(
                    f"""
                    <div class="notif-card">
                        <div><b>{n['Mesaj']}</b></div>
                        <div style="margin-top:4px;">Önerilen saat: <b>{n['OnerilenSaat'] or '—'}</b> · Durum: <b>{durum_tr}</b></div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                if n["Durum"] == "Gonderildi":
                    b1, b2, _ = st.columns([1.4, 1, 3])
                    with b1:
                        if st.button("Önerilen Saati Kabul Et", key=f"acc_{n['BildirimID']}"):
                            parsed = parse_suggested_range(n["OnerilenSaat"] or "")
                            try:
                                if parsed and n["RandevuID"]:
                                    conn.execute(
                                        """
                                        UPDATE Randevular
                                        SET BaslangicZamani = ?, BitisZamani = ?, Durum = 'Onaylandi'
                                        WHERE RandevuID = ? AND MusteriID = ?
                                        """,
                                        (parsed[0], parsed[1], n["RandevuID"], mid),
                                    )
                                conn.execute(
                                    "UPDATE RandevuBildirimleri SET Durum = 'Kabul Edildi' WHERE BildirimID = ?",
                                    (n["BildirimID"],),
                                )
                                conn.commit()
                                st.session_state.last_booking_msg = (
                                    f"Önerilen saat onaylandı ({n['OnerilenSaat']})."
                                )
                                st.rerun()
                            except sqlite3.IntegrityError as e:
                                st.error(f"Saat güncellenemedi (çakışma): {e}")
                    with b2:
                        if st.button("Reddet", key=f"rej_{n['BildirimID']}"):
                            conn.execute(
                                "UPDATE RandevuBildirimleri SET Durum = 'Reddedildi' WHERE BildirimID = ?",
                                (n["BildirimID"],),
                            )
                            conn.commit()
                            st.rerun()
        else:
            st.caption("Henüz yeni bir bildirim bulunmuyor.")

        st.markdown("### Onaylı Randevularım")
        my_appts = conn.execute(
            """
            SELECT r.RandevuID, p.Ad || ' ' || p.Soyad AS Uzman, h.HizmetAdi AS Hizmet,
                   h.Fiyat AS Fiyat, r.BaslangicZamani AS Baslangic, r.BitisZamani AS Bitis, r.Durum
            FROM Randevular r
            JOIN Personel p ON r.PersonelID = p.PersonelID
            JOIN Hizmetler h ON r.HizmetID = h.HizmetID
            WHERE r.MusteriID = ?
              AND r.Durum IN ('Onaylandi', 'Tamamlandi')
            ORDER BY r.BaslangicZamani DESC
            """,
            (mid,),
        ).fetchall()
        if my_appts:
            st.dataframe([dict(r) for r in my_appts], use_container_width=True, hide_index=True)
            active_ids = [r["RandevuID"] for r in my_appts if r["Durum"] == "Onaylandi"]
            if active_ids:
                c_sel, c_btn = st.columns([3, 1.2])
                with c_sel:
                    cancel_id = st.selectbox("İptal edilecek randevu", active_ids, key="cancel_sel")
                with c_btn:
                    if st.button("Randevuyu İptal Et", use_container_width=True):
                        conn.execute(
                            "UPDATE Randevular SET Durum = 'Iptal' WHERE RandevuID = ? AND MusteriID = ?",
                            (cancel_id, mid),
                        )
                        conn.commit()
                        st.rerun()
        else:
            st.caption("Henüz onaylanmış randevunuz bulunmuyor.")


def render_owner_panel():
    approved_appts = conn.execute(
        "SELECT COUNT(*) AS c FROM Randevular WHERE Durum IN ('Onaylandi', 'Tamamlandi')"
    ).fetchone()["c"]
    pending_appts = conn.execute("SELECT COUNT(*) AS c FROM Randevular WHERE Durum = 'Beklemede'").fetchone()["c"]
    total_rev = conn.execute(
        """
        SELECT COALESCE(SUM(CASE WHEN r.Durum IN ('Onaylandi', 'Tamamlandi') THEN h.Fiyat ELSE 0 END), 0) AS s
        FROM Randevular r JOIN Hizmetler h ON r.HizmetID = h.HizmetID
        """
    ).fetchone()["s"]
    open_notifs = conn.execute(
        "SELECT COUNT(*) AS c FROM RandevuBildirimleri WHERE Durum = 'Gonderildi'"
    ).fetchone()["c"]

    st.markdown(
        f"""
        <div class="kpi-grid">
            <div class="kpi-card"><div class="kpi-label">Onaylı Randevu</div><div class="kpi-val">{approved_appts}</div></div>
            <div class="kpi-card"><div class="kpi-label">Onay Bekleyen</div><div class="kpi-val">{pending_appts}</div></div>
            <div class="kpi-card"><div class="kpi-label">Onaylı Ciro</div><div class="kpi-val">{total_rev:,.0f} ₺</div></div>
            <div class="kpi-card"><div class="kpi-label">Yanıt Bekleyen Bildirim</div><div class="kpi-val">{open_notifs}</div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Onay bekleyen eski kayıtlar varsa buradan tek tıkla onaylanabilir
    pending_rows = conn.execute(
        """
        SELECT r.RandevuID, m.Ad || ' ' || m.Soyad AS Musteri, p.Ad || ' ' || p.Soyad AS Uzman,
               h.HizmetAdi, r.BaslangicZamani, r.BitisZamani
        FROM Randevular r
        JOIN Musteriler m ON r.MusteriID = m.MusteriID
        JOIN Personel p ON r.PersonelID = p.PersonelID
        JOIN Hizmetler h ON r.HizmetID = h.HizmetID
        WHERE r.Durum = 'Beklemede'
        ORDER BY r.BaslangicZamani
        """
    ).fetchall()
    if pending_rows:
        st.markdown("### Onay Bekleyen Kayıtlar (Listeye Almak İçin Onaylayın)")
        p_map = {
            f"#{p['RandevuID']} — {p['Musteri']} · {p['HizmetAdi']} ({p['BaslangicZamani']})": p["RandevuID"]
            for p in pending_rows
        }
        pc1, pc2 = st.columns([3.5, 1.2])
        with pc1:
            sel_pending = st.selectbox("Bekleyen Randevu", list(p_map.keys()), key="pending_approve_sel")
        with pc2:
            if st.button("Randevuyu Onayla", use_container_width=True):
                conn.execute(
                    "UPDATE Randevular SET Durum = 'Onaylandi' WHERE RandevuID = ?",
                    (p_map[sel_pending],),
                )
                conn.commit()
                st.rerun()

    f1, f2 = st.columns([1.2, 1.2])
    with f1:
        durum_filtre = st.selectbox(
            "Durum Filtresi",
            ["Onaylı Randevular", "Onaylandi", "Tamamlandi", "Tümü", "Beklemede", "Iptal"],
            index=0,
        )
    with f2:
        tarih_filtre = st.text_input("Tarih Filtresi (YYYY-MM-DD)", placeholder="Boş bırakılırsa tüm günler")

    query = "SELECT * FROM vw_RandevuDetay WHERE 1=1"
    params = []
    if durum_filtre == "Onaylı Randevular":
        query += " AND Durum IN ('Onaylandi', 'Tamamlandi')"
    elif durum_filtre != "Tümü":
        query += " AND Durum = ?"
        params.append(durum_filtre)
    if tarih_filtre.strip():
        query += " AND substr(BaslangicZamani, 1, 10) = ?"
        params.append(tarih_filtre.strip())
    query += " ORDER BY BaslangicZamani"

    rows = conn.execute(query, params).fetchall()
    st.markdown("### Randevu Listesi")
    st.dataframe([dict(r) for r in rows], use_container_width=True, hide_index=True)

    col_a, col_b = st.columns([1.15, 1], gap="large")
    appts = conn.execute(
        """
        SELECT r.RandevuID, r.MusteriID, m.Ad || ' ' || m.Soyad AS Musteri,
               r.PersonelID, r.BaslangicZamani, r.BitisZamani, r.Durum
        FROM Randevular r
        JOIN Musteriler m ON r.MusteriID = m.MusteriID
        ORDER BY r.RandevuID DESC
        """
    ).fetchall()
    appt_map = {
        f"#{r['RandevuID']} — {r['Musteri']} ({r['BaslangicZamani']} | {r['Durum']})": r
        for r in appts
    }

    with col_a:
        st.markdown("### Randevu Düzenle & Ödeme")
        if appt_map:
            with st.form("manage_appt_form"):
                sec_key = st.selectbox("Randevu Seç", list(appt_map.keys()))
                r_row = appt_map[sec_key]
                yeni_bas = st.text_input("Başlangıç (YYYY-MM-DD HH:MM)", value=r_row["BaslangicZamani"])
                yeni_bit = st.text_input("Bitiş (YYYY-MM-DD HH:MM)", value=r_row["BitisZamani"])
                yeni_durum = st.selectbox(
                    "Durum",
                    ["Beklemede", "Onaylandi", "Tamamlandi", "Iptal"],
                    index=["Beklemede", "Onaylandi", "Tamamlandi", "Iptal"].index(r_row["Durum"]),
                )
                tutar = st.number_input("Ödeme Tutarı (₺)", min_value=0.0, value=1600.0, step=100.0)
                yontem = st.selectbox("Ödeme Yöntemi", ["Kart", "Nakit", "Havale"])
                save_btn = st.form_submit_button("Kaydet", use_container_width=True)

            if save_btn:
                try:
                    conn.execute(
                        """
                        UPDATE Randevular
                        SET BaslangicZamani = ?, BitisZamani = ?, Durum = ?
                        WHERE RandevuID = ?
                        """,
                        (normalize_dt(yeni_bas), normalize_dt(yeni_bit), yeni_durum, r_row["RandevuID"]),
                    )
                    conn.execute(
                        """
                        INSERT INTO Odemeler (RandevuID, Tutar, OdemeYontemi)
                        VALUES (?, ?, ?)
                        ON CONFLICT(RandevuID) DO UPDATE SET
                            Tutar = excluded.Tutar,
                            OdemeYontemi = excluded.OdemeYontemi
                        """,
                        (r_row["RandevuID"], tutar, yontem),
                    )
                    conn.commit()
                    st.success(f"Randevu #{r_row['RandevuID']} güncellendi.")
                    st.rerun()
                except sqlite3.IntegrityError as e:
                    st.error(f"Çakışma hatası: {e}")

    with col_b:
        st.markdown("### Müşteriye Geri Bildirim Gönder")
        if appt_map:
            with st.form("feedback_form"):
                sec_fb = st.selectbox("İlgili Randevu", list(appt_map.keys()), key="fb_sel")
                r_fb = appt_map[sec_fb]
                onerilen = st.text_input("Önerilen Saat", value="2026-12-29 13:00 – 14:00")
                mesaj = st.text_area(
                    "Mesaj",
                    value="Seçtiğiniz saatte çakışma bulunmaktadır. Önerilen saatte gelebilir misiniz?",
                )
                send_fb = st.form_submit_button("Bildirim Gönder", use_container_width=True)

            if send_fb:
                conn.execute(
                    """
                    INSERT INTO RandevuBildirimleri (RandevuID, MusteriID, Mesaj, OnerilenSaat)
                    VALUES (?, ?, ?, ?)
                    """,
                    (r_fb["RandevuID"], r_fb["MusteriID"], mesaj.strip(), onerilen.strip()),
                )
                conn.commit()
                st.success("Bildirim müşteriye iletildi.")
                st.rerun()

    st.markdown("### Uzman Performansı")
    ozet = conn.execute(
        """
        SELECT
            p.Ad || ' ' || p.Soyad AS Uzman,
            p.UzmanlikAlani AS Alan,
            COUNT(CASE WHEN r.Durum IN ('Onaylandi', 'Tamamlandi') THEN r.RandevuID END) AS OnayliRandevu,
            COALESCE(SUM(CASE WHEN r.Durum IN ('Onaylandi', 'Tamamlandi') THEN h.Fiyat ELSE 0 END), 0) AS Ciro
        FROM Personel p
        LEFT JOIN Randevular r ON p.PersonelID = r.PersonelID
        LEFT JOIN Hizmetler h ON r.HizmetID = h.HizmetID
        GROUP BY p.PersonelID
        ORDER BY Ciro DESC, Uzman ASC
        """
    ).fetchall()
    st.dataframe([dict(r) for r in ozet], use_container_width=True, hide_index=True)


if st.session_state.role is None:
    render_entry_screen()
else:
    st.markdown(
        f"""
        <div class="topbar">
            <div class="topbar-title">Nukus Beauty House</div>
            <div class="topbar-role">{st.session_state.user_name}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    c_sp, c_out = st.columns([8.5, 1.5])
    with c_out:
        if st.button("Çıkış Yap", use_container_width=True):
            st.session_state.role = None
            st.session_state.musteri_id = None
            st.session_state.user_name = ""
            st.session_state.last_booking_msg = ""
            st.rerun()

    if st.session_state.role == "client":
        render_client_panel()
    else:
        render_owner_panel()

conn.close()