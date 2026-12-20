import os

import requests
import streamlit as st
import pandas as pd

import altair as alt


# API kapcsolat
API_URL = os.getenv(
    "API_URL",
    "http://127.0.0.1:8000"
)


# Oldal beállításai
st.set_page_config(
    page_title="Masszázs Salon",
    page_icon="🌹",
    layout="centered"
)


# Főcím
st.title("Masszázs Salon")
st.subheader("Foglalj időpontot online!")

st.write(
    "Válaszd ki a számodra megfelelő kezelést "
    "és foglalj időpontot néhány egyszerű lépésben."
)


# Szolgáltatások lekérdezése
def get_services():

    try:
        response = requests.get(
            f"{API_URL}/services/",
            timeout=10
        )

        response.raise_for_status()

        return response.json()

    except requests.RequestException:
        st.error("Nem sikerült betölteni a szolgáltatásokat.")
        return []


# Masszőrök lekérdezése
def get_masseurs():

    try:
        response = requests.get(
            f"{API_URL}/masseurs/",
            timeout=10
        )

        response.raise_for_status()

        return response.json()

    except requests.RequestException:
        st.error("Nem sikerült betölteni a masszőröket.")
        return []


# Adatok betöltése
services = get_services()
masseurs = get_masseurs()


st.divider()

st.header("Időpontfoglalás")


# Szolgáltatás kiválasztása
if services:

    selected_service = st.selectbox(
        "Válassz szolgáltatást",
        services,
        format_func=lambda service: (
            f"{service['name']} - "
            f"{service['duration']} perc - "
            f"{service['price']} Ft"
        )
    )

else:
    selected_service = None


# Masszőr kiválasztása
if masseurs:

    selected_masseur = st.selectbox(
        "Válassz masszőrt",
        masseurs,
        format_func=lambda masseur: masseur["name"]
    )

else:
    selected_masseur = None


# Vendégadatok
st.subheader("Személyes adatok")

customer_name = st.text_input("Teljes név")

customer_email = st.text_input("E-mail-cím")

customer_phone = st.text_input("Telefonszám")


# Időpont kiválasztása
st.subheader("Időpont")

selected_date = st.date_input("Válassz dátumot")

selected_time = st.time_input("Válassz kezdési időpont")


# Foglalás gomb
if st.button("Időpont lefoglalása"):

    if not all([
        selected_service,
        selected_masseur,
        customer_name,
        customer_email,
        customer_phone
    ]):

        st.warning("Kérlek, tölts ki minden mezőt!")

    else:

        try:
            # Vendég létrehozása
            customer_response = requests.post(
                f"{API_URL}/customers/",
                json={
                    "name": customer_name,
                    "email": customer_email,
                    "phone": customer_phone
                },
                timeout=10
            )

            customer_response.raise_for_status()

            customer_id = customer_response.json()["id"]

            # Dátum és idő összekapcsolása
            appointment_datetime = (
                f"{selected_date}T{selected_time}"
            )

            # Foglalás létrehozása
            appointment_response = requests.post(
                f"{API_URL}/appointments/",
                json={
                    "customer_id": customer_id,
                    "masseur_id": selected_masseur["id"],
                    "service_id": selected_service["id"],
                    "start_at": appointment_datetime
                },
                timeout=10
            )

            appointment_response.raise_for_status()

            st.success("Sikeres időpontfoglalás! ")

            st.write(
                f"Foglalási azonosító: "
                f"{appointment_response.json()['id']}"
            )

        except requests.RequestException as error:

            if error.response is not None:
                st.error(
                    error.response.json().get(
                        "detail",
                        "Nem sikerült a foglalás."
                    )
                )
            else:
                st.error("Nem sikerült kapcsolódni a szerverhez.")
st.write("Masszázs Salon frontend betöltve! ")


# ADMINISZTRÁCIÓS FELÜLET

st.divider()

st.header("Adminisztráció")
st.write("Foglalások kezelése")


# Foglalások lekérdezése
def get_appointments():

    try:
        response = requests.get(
            f"{API_URL}/appointments/",
            timeout=10
        )

        response.raise_for_status()

        return response.json()

    except requests.RequestException:
        st.error("Nem sikerült betölteni a foglalásokat.")
        return []


# Foglalások betöltése
appointments = get_appointments()


if appointments:

    # Csak aktív foglalások megjelenítése
    active_appointments = [
        appointment
        for appointment in appointments
        if appointment["status"] == "booked"
    ]

    st.subheader("Aktuális foglalások")

    if active_appointments:

        st.dataframe(
            [
                {
                    "Foglalási azonosító": appointment["id"],
                    "Vendég azonosító": appointment["customer_id"],
                    "Masszőr azonosító": appointment["masseur_id"],
                    "Szolgáltatás azonosító": appointment["service_id"],
                    "Kezdés": appointment["start_at"],
                    "Állapot": appointment["status"]
                }
                for appointment in active_appointments
            ],
            use_container_width=True
        )

        # Foglalás kiválasztása
        selected_appointment = st.selectbox(
            "Válaszd ki a lemondandó foglalást:",
            active_appointments,
            format_func=lambda appointment: (
                f"Foglalás #{appointment['id']} "
                f"- {appointment['start_at']}"
            )
        )

        # Foglalás lemondása
        if st.button("Foglalás lemondása"):

            try:
                response = requests.delete(
                    f"{API_URL}/appointments/"
                    f"{selected_appointment['id']}",
                    timeout=10
                )

                response.raise_for_status()

                st.success("A foglalást sikeresen lemondtuk!")

                st.rerun()

            except requests.RequestException:
                st.error("Nem sikerült lemondani a foglalást.")

    else:
        st.info("Jelenleg nincs aktív foglalás.")

else:
    st.info("Még nincsenek foglalások.")


# STATISZTIKÁK

st.divider()
st.header("Statisztikák")

# Csak az aktív foglalásokat vizsgáljuk
active_for_stats = [
    appointment
    for appointment in appointments
    if appointment["status"] == "booked"
]

# Aktív foglalások száma
st.metric(
    "Aktív foglalások száma",
    len(active_for_stats)
)

# Szolgáltatások azonosítója és neve
service_names = {
    service["id"]: service["name"]
    for service in services
}

# Foglalások összeszámolása szolgáltatásonként
booking_counts = {}

for appointment in active_for_stats:
    service_id = appointment["service_id"]

    service_name = service_names.get(
        service_id,
        f"Szolgáltatás #{service_id}"
    )

    booking_counts[service_name] = (
        booking_counts.get(service_name, 0) + 1
    )

# Diagram
st.subheader("Foglalások szolgáltatásonként")

if booking_counts:
    chart_data = pd.DataFrame(
        list(booking_counts.items()),
        columns=["Szolgáltatás", "Foglalások száma"]
    )

    chart_data = chart_data.set_index("Szolgáltatás")
    chart = alt.Chart(chart_data.reset_index()).mark_bar().encode(
        x=alt.X(
            "Foglalások száma:Q",
            scale=alt.Scale(domain=[0, max(booking_counts.values()) + 1]),
            axis=alt.Axis(tickMinStep=1, format="d")
        ),
        y=alt.Y(
            "Szolgáltatás:N",
            sort="-x"
        )
    )

    st.altair_chart(
        chart, 
        use_container_width=True
    )
else:
    st.info("Még nincs aktív foglalás.")