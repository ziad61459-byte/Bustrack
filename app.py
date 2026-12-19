from flask import Flask, render_template, request, redirect, url_for, jsonify
import sqlite3
import json
import urllib.request
import urllib.parse
import math
from datetime import datetime

app = Flask(__name__)

DATABASE = "bus.db"


# Database Connection
def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


# Calculate Distance Between Two Coordinates (Meters)
def calculate_distance(lat1, lon1, lat2, lon2):

    lat1 = math.radians(lat1)
    lon1 = math.radians(lon1)
    lat2 = math.radians(lat2)
    lon2 = math.radians(lon2)

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2)
        * math.sin(dlon / 2) ** 2
    )

    return 6371000 * 2 * math.atan2(
        math.sqrt(a),
        math.sqrt(1 - a)
    )


# Convert City Name to Coordinates
def get_coordinates(place_name):

    search_name = f"{place_name}, Egypt"

    params = urllib.parse.urlencode({
        "q": search_name,
        "format": "jsonv2",
        "limit": 1
    })

    url = "https://nominatim.openstreetmap.org/search?" + params

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "BusManagementSystem/1.0"}
    )

    with urllib.request.urlopen(req, timeout=15) as response:
        results = json.loads(response.read().decode("utf-8"))

    if not results:
        return None

    return (
        float(results[0]["lat"]),
        float(results[0]["lon"])
    )


# Get Road Route Between Two Cities
def get_road_route(start_point, end_point):

    start = get_coordinates(start_point)
    end = get_coordinates(end_point)

    if not start or not end:
        return None

    start_lat, start_lon = start
    end_lat, end_lon = end

    url = (
        f"https://router.project-osrm.org/route/v1/driving/"
        f"{start_lon},{start_lat};{end_lon},{end_lat}"
        f"?overview=full&geometries=geojson"
    )

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "BusManagementSystem/1.0"}
    )

    with urllib.request.urlopen(req, timeout=20) as response:
        data = json.loads(response.read().decode("utf-8"))

    if data.get("code") != "Ok" or not data.get("routes"):
        return None

    route = data["routes"][0]

    return {
        "coordinates": [
            [point[1], point[0]]
            for point in route["geometry"]["coordinates"]
        ],
        "distance": route["distance"],
        "duration": route["duration"]
    }


# Create Database
def init_db():

    conn = get_db_connection()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS buses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bus_number TEXT NOT NULL,
            plate_number TEXT NOT NULL,
            capacity INTEGER NOT NULL,
            model TEXT NOT NULL,
            status TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS routes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            route_name TEXT NOT NULL,
            start_point TEXT NOT NULL,
            end_point TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS crowding (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bus_id INTEGER NOT NULL,
            crowding_percentage INTEGER NOT NULL,
            FOREIGN KEY (bus_id) REFERENCES buses(id)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS trips (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bus_id INTEGER NOT NULL,
            route_id INTEGER NOT NULL,
            departure_time TEXT NOT NULL,
            arrival_time TEXT NOT NULL,
            trip_status TEXT NOT NULL,
            FOREIGN KEY (bus_id) REFERENCES buses(id),
            FOREIGN KEY (route_id) REFERENCES routes(id)
        )
    """)

    # Add simulation columns to trips table
    trip_columns = [
        "current_latitude REAL",
        "current_longitude REAL",
        "is_simulating INTEGER DEFAULT 0",
        "remaining_distance REAL",
        "route_coordinates TEXT",
        "total_distance REAL",
        "total_duration REAL",
        "simulation_index INTEGER DEFAULT 0"
    ]

    for column in trip_columns:
        try:
            conn.execute(
                f"ALTER TABLE trips ADD COLUMN {column}"
            )
        except sqlite3.OperationalError:
            pass

    conn.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message TEXT NOT NULL,
            notification_type TEXT NOT NULL,
            created_at TEXT NOT NULL,
            is_read INTEGER DEFAULT 0
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS bus_locations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bus_id INTEGER NOT NULL,
            location_name TEXT NOT NULL,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (bus_id) REFERENCES buses(id)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bus_id INTEGER,
            rating INTEGER NOT NULL,
            comment TEXT,
            created_at TEXT
        )
    """)

    conn.commit()
    conn.close()


# Home Page
@app.route("/")
def home():
    return render_template("index.html")


# View All Buses
@app.route("/buses")
def buses():

    conn = get_db_connection()

    all_buses = conn.execute(
        "SELECT * FROM buses"
    ).fetchall()

    conn.close()

    return render_template("buses.html", buses=all_buses)


# Add Bus
@app.route("/add_bus", methods=["GET", "POST"])
def add_bus():

    if request.method == "POST":

        bus_number = request.form["bus_number"]
        plate_number = request.form["plate_number"]
        capacity = request.form["capacity"]
        model = request.form["model"]
        status = request.form["status"]

        conn = get_db_connection()

        conn.execute("""
            INSERT INTO buses
            (bus_number, plate_number, capacity, model, status)
            VALUES (?, ?, ?, ?, ?)
        """, (
            bus_number,
            plate_number,
            capacity,
            model,
            status
        ))

        conn.commit()
        conn.close()

        return redirect(url_for("buses"))

    return render_template("bus_form.html", bus=None)


# Update Bus
@app.route("/edit_bus/<int:id>", methods=["GET", "POST"])
def edit_bus(id):

    conn = get_db_connection()

    bus = conn.execute(
        "SELECT * FROM buses WHERE id = ?",
        (id,)
    ).fetchone()

    if bus is None:
        conn.close()
        return "Bus not found", 404

    if request.method == "POST":

        conn.execute("""
            UPDATE buses
            SET bus_number = ?,
                plate_number = ?,
                capacity = ?,
                model = ?,
                status = ?
            WHERE id = ?
        """, (
            request.form["bus_number"],
            request.form["plate_number"],
            request.form["capacity"],
            request.form["model"],
            request.form["status"],
            id
        ))

        conn.commit()
        conn.close()

        return redirect(url_for("buses"))

    conn.close()

    return render_template("bus_form.html", bus=bus)


# Delete Bus
@app.route("/delete_bus/<int:id>", methods=["POST"])
def delete_bus(id):

    conn = get_db_connection()

    conn.execute(
        "DELETE FROM buses WHERE id = ?",
        (id,)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("buses"))


# View All Routes
@app.route("/routes")
def routes():

    conn = get_db_connection()

    all_routes = conn.execute(
        "SELECT * FROM routes"
    ).fetchall()

    conn.close()

    return render_template("routes.html", routes=all_routes)


# Add Route
@app.route("/add_route", methods=["GET", "POST"])
def add_route():

    if request.method == "POST":

        route_name = request.form["route_name"]
        start_point = request.form["start_point"]
        end_point = request.form["end_point"]

        conn = get_db_connection()

        conn.execute("""
            INSERT INTO routes
            (route_name, start_point, end_point)
            VALUES (?, ?, ?)
        """, (
            route_name,
            start_point,
            end_point
        ))

        conn.commit()
        conn.close()

        return redirect(url_for("routes"))

    return render_template("route_form.html", route=None)


# Edit Route
@app.route("/edit_route/<int:id>", methods=["GET", "POST"])
def edit_route(id):

    conn = get_db_connection()

    route = conn.execute(
        "SELECT * FROM routes WHERE id = ?",
        (id,)
    ).fetchone()

    if route is None:
        conn.close()
        return "Route not found", 404

    if request.method == "POST":

        conn.execute("""
            UPDATE routes
            SET route_name = ?,
                start_point = ?,
                end_point = ?
            WHERE id = ?
        """, (
            request.form["route_name"],
            request.form["start_point"],
            request.form["end_point"],
            id
        ))

        conn.commit()
        conn.close()

        return redirect(url_for("routes"))

    conn.close()

    return render_template("route_form.html", route=route)


# Delete Route
@app.route("/delete_route/<int:id>", methods=["POST"])
def delete_route(id):

    conn = get_db_connection()

    conn.execute(
        "DELETE FROM routes WHERE id = ?",
        (id,)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("routes"))


# View Crowding Levels
@app.route("/crowding")
def crowding():

    conn = get_db_connection()

    crowding_data = conn.execute("""
        SELECT buses.id AS bus_id,
               buses.bus_number,
               crowding.id,
               crowding.crowding_percentage
        FROM buses
        LEFT JOIN crowding
        ON buses.id = crowding.bus_id
    """).fetchall()

    conn.close()

    return render_template(
        "crowding.html",
        crowding_data=crowding_data
    )


# Update Crowding Level
@app.route("/update_crowding/<int:bus_id>", methods=["GET", "POST"])
def update_crowding(bus_id):

    conn = get_db_connection()

    bus = conn.execute(
        "SELECT * FROM buses WHERE id = ?",
        (bus_id,)
    ).fetchone()

    if bus is None:
        conn.close()
        return "Bus not found", 404

    if request.method == "POST":

        percentage = int(
            request.form["crowding_percentage"]
        )

        if percentage < 0 or percentage > 100:
            conn.close()
            return "Percentage must be between 0 and 100", 400

        existing = conn.execute(
            "SELECT * FROM crowding WHERE bus_id = ?",
            (bus_id,)
        ).fetchone()

        if existing:

            conn.execute("""
                UPDATE crowding
                SET crowding_percentage = ?
                WHERE bus_id = ?
            """, (
                percentage,
                bus_id
            ))

        else:

            conn.execute("""
                INSERT INTO crowding
                (bus_id, crowding_percentage)
                VALUES (?, ?)
            """, (
                bus_id,
                percentage
            ))

        conn.commit()
        conn.close()

        return redirect(url_for("crowding"))

    conn.close()

    return render_template("crowding_form.html", bus=bus)


# View All Trips with ETA
@app.route("/trips")
def trips():

    conn = get_db_connection()

    all_trips = conn.execute("""
        SELECT trips.*,
               buses.bus_number,
               routes.route_name,
               routes.start_point,
               routes.end_point
        FROM trips
        JOIN buses ON trips.bus_id = buses.id
        JOIN routes ON trips.route_id = routes.id
    """).fetchall()

    updated_trips = []

    for trip in all_trips:

        trip = dict(trip)

        total_distance = trip["total_distance"]
        total_duration = trip["total_duration"]
        remaining_distance = trip["remaining_distance"]

        if (
            total_distance is not None
            and total_distance > 0
            and total_duration is not None
            and remaining_distance is not None
        ):

            remaining_ratio = min(
                max(remaining_distance / total_distance, 0),
                1
            )

            eta_seconds = remaining_ratio * total_duration

            trip["eta_minutes"] = round(eta_seconds / 60)

        else:
            trip["eta_minutes"] = None

        updated_trips.append(trip)

    conn.close()

    return render_template(
        "trips.html",
        trips=updated_trips
    )


# View Trip History
@app.route("/trip_history")
def trip_history():

    conn = get_db_connection()

    completed_trips = conn.execute("""
        SELECT trips.*,
               buses.bus_number,
               routes.route_name,
               routes.start_point,
               routes.end_point
        FROM trips
        JOIN buses ON trips.bus_id = buses.id
        JOIN routes ON trips.route_id = routes.id
        WHERE trips.trip_status = 'Completed'
    """).fetchall()

    conn.close()

    return render_template(
        "trip_history.html",
        trips=completed_trips
    )


# Add Trip
@app.route("/add_trip", methods=["GET", "POST"])
def add_trip():

    conn = get_db_connection()

    if request.method == "POST":

        bus_id = request.form["bus_id"]
        route_id = request.form["route_id"]

        route = conn.execute(
            "SELECT * FROM routes WHERE id = ?",
            (route_id,)
        ).fetchone()

        if route is None:
            conn.close()
            return "Route not found"

        try:
            road_route = get_road_route(
                route["start_point"],
                route["end_point"]
            )
        except Exception as e:
            conn.close()
            return f"Could not find road route: {e}"

        if road_route is None:
            conn.close()
            return "Could not find road route. Please try again."

        coordinates = road_route["coordinates"]

        start_latitude = coordinates[0][0]
        start_longitude = coordinates[0][1]

        conn.execute("""
            INSERT INTO trips (
                bus_id,
                route_id,
                departure_time,
                arrival_time,
                trip_status,
                current_latitude,
                current_longitude,
                is_simulating,
                remaining_distance,
                route_coordinates,
                total_distance,
                total_duration,
                simulation_index
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            bus_id,
            route_id,
            request.form["departure_time"],
            request.form["arrival_time"],
            request.form["trip_status"],
            start_latitude,
            start_longitude,
            0,
            road_route["distance"],
            json.dumps(coordinates),
            road_route["distance"],
            road_route["duration"],
            0
        ))

        conn.commit()
        conn.close()

        return redirect(url_for("trips"))

    buses = conn.execute(
        "SELECT * FROM buses"
    ).fetchall()

    routes = conn.execute(
        "SELECT * FROM routes"
    ).fetchall()

    conn.close()

    return render_template(
        "trip_form.html",
        buses=buses,
        routes=routes
    )


# Edit Trip
@app.route("/edit_trip/<int:trip_id>", methods=["GET", "POST"])
def edit_trip(trip_id):

    conn = get_db_connection()

    trip = conn.execute(
        "SELECT * FROM trips WHERE id = ?",
        (trip_id,)
    ).fetchone()

    if trip is None:
        conn.close()
        return "Trip not found", 404

    if request.method == "POST":

        bus_id = request.form["bus_id"]
        route_id = request.form["route_id"]

        conn.execute("""
            UPDATE trips
            SET bus_id = ?,
                route_id = ?,
                departure_time = ?,
                arrival_time = ?,
                trip_status = ?
            WHERE id = ?
        """, (
            bus_id,
            route_id,
            request.form["departure_time"],
            request.form["arrival_time"],
            request.form["trip_status"],
            trip_id
        ))

        conn.commit()
        conn.close()

        return redirect(url_for("trips"))

    buses = conn.execute(
        "SELECT * FROM buses"
    ).fetchall()

    routes = conn.execute(
        "SELECT * FROM routes"
    ).fetchall()

    conn.close()

    return render_template(
        "edit_trip_form.html",
        trip=trip,
        buses=buses,
        routes=routes
    )


# Delete Trip
@app.route("/delete_trip/<int:trip_id>", methods=["POST"])
def delete_trip(trip_id):

    conn = get_db_connection()

    conn.execute(
        "DELETE FROM trips WHERE id = ?",
        (trip_id,)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("trips"))


# View Notifications
@app.route("/notifications")
def notifications():

    conn = get_db_connection()

    all_notifications = conn.execute("""
        SELECT * FROM notifications
        ORDER BY id DESC
    """).fetchall()

    conn.close()

    return render_template(
        "notifications.html",
        notifications=all_notifications
    )


# Add Notification
@app.route("/add_notification", methods=["GET", "POST"])
def add_notification():

    if request.method == "POST":

        conn = get_db_connection()

        conn.execute("""
            INSERT INTO notifications
            (message, notification_type, created_at)
            VALUES (?, ?, ?)
        """, (
            request.form["message"],
            request.form["notification_type"],
            datetime.now().strftime("%Y-%m-%d %H:%M")
        ))

        conn.commit()
        conn.close()

        return redirect(url_for("notifications"))

    return render_template("notification_form.html")


# Delete Notification
@app.route("/delete_notification/<int:notification_id>", methods=["POST"])
def delete_notification(notification_id):

    conn = get_db_connection()

    notification = conn.execute(
        "SELECT id FROM notifications WHERE id = ?",
        (notification_id,)
    ).fetchone()

    if notification is None:
        conn.close()
        return "Notification not found", 404

    conn.execute(
        "DELETE FROM notifications WHERE id = ?",
        (notification_id,)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("notifications"))


# View Bus Locations
@app.route("/locations")
def locations():

    conn = get_db_connection()

    all_locations = conn.execute("""
        SELECT bus_locations.*, buses.bus_number
        FROM bus_locations
        JOIN buses ON bus_locations.bus_id = buses.id
    """).fetchall()

    all_trips = conn.execute("""
        SELECT
            trips.id AS trip_id,
            trips.current_latitude,
            trips.current_longitude,
            trips.is_simulating,
            buses.bus_number,
            routes.route_name
        FROM trips
        JOIN buses ON trips.bus_id = buses.id
        JOIN routes ON trips.route_id = routes.id
        WHERE trips.current_latitude IS NOT NULL
          AND trips.current_longitude IS NOT NULL
    """).fetchall()

    conn.close()

    return render_template(
        "locations.html",
        locations=all_locations,
        trips=all_trips
    )


# Delete Bus Location
@app.route("/delete_location/<int:location_id>", methods=["POST"])
def delete_location(location_id):

    conn = get_db_connection()

    location = conn.execute(
        "SELECT id FROM bus_locations WHERE id = ?",
        (location_id,)
    ).fetchone()

    if location is None:
        conn.close()
        return "Location not found", 404

    conn.execute(
        "DELETE FROM bus_locations WHERE id = ?",
        (location_id,)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("locations"))


# Stop Bus Simulation
@app.route("/stop_simulation/<int:trip_id>", methods=["POST"])
def stop_simulation(trip_id):

    conn = get_db_connection()

    trip = conn.execute(
        "SELECT * FROM trips WHERE id = ?",
        (trip_id,)
    ).fetchone()

    if trip is None:
        conn.close()
        return jsonify({"error": "Trip not found"}), 404

    conn.execute("""
        UPDATE trips
        SET is_simulating = 0
        WHERE id = ?
    """, (trip_id,))

    conn.commit()
    conn.close()

    return jsonify({"success": True})


# Start / Resume Bus Simulation
@app.route("/start_simulation/<int:trip_id>", methods=["POST"])
def start_simulation(trip_id):

    conn = get_db_connection()

    trip = conn.execute(
        "SELECT * FROM trips WHERE id = ?",
        (trip_id,)
    ).fetchone()

    if trip is None:
        conn.close()
        return jsonify({"error": "Trip not found"}), 404

    if not trip["route_coordinates"]:
        conn.close()
        return jsonify({"error": "Route coordinates not found"}), 400

    conn.execute("""
        UPDATE trips
        SET is_simulating = 1
        WHERE id = ?
    """, (trip_id,))

    conn.commit()
    conn.close()

    return jsonify({"success": True})


# Restart Bus Simulation
@app.route("/restart_simulation/<int:trip_id>", methods=["POST"])
def restart_simulation(trip_id):

    conn = get_db_connection()

    trip = conn.execute(
        "SELECT * FROM trips WHERE id = ?",
        (trip_id,)
    ).fetchone()

    if trip is None:
        conn.close()
        return jsonify({"error": "Trip not found"}), 404

    if not trip["route_coordinates"]:
        conn.close()
        return jsonify({"error": "Route coordinates not found"}), 400

    coordinates = json.loads(trip["route_coordinates"])

    start_latitude, start_longitude = coordinates[0]

    conn.execute("""
        UPDATE trips
        SET is_simulating = 1,
            simulation_index = 0,
            current_latitude = ?,
            current_longitude = ?,
            remaining_distance = total_distance,
            trip_status = 'Scheduled'
        WHERE id = ?
    """, (
        start_latitude,
        start_longitude,
        trip_id
    ))

    conn.commit()
    conn.close()

    return jsonify({"success": True})


# Move Bus Simulation
@app.route("/move_bus/<int:trip_id>")
def move_bus(trip_id):

    conn = get_db_connection()

    trip = conn.execute(
        "SELECT * FROM trips WHERE id = ?",
        (trip_id,)
    ).fetchone()

    if trip is None:
        conn.close()
        return jsonify({"error": "Trip not found"}), 404

    if not trip["is_simulating"]:
        conn.close()
        return jsonify({"stopped": True})

    if not trip["route_coordinates"]:
        conn.close()
        return jsonify({"error": "Route coordinates not found"}), 400

    coordinates = json.loads(trip["route_coordinates"])

    index = trip["simulation_index"]

    # Check if the trip has finished
    if index >= len(coordinates) - 1:

        conn.execute("""
            UPDATE trips
            SET is_simulating = 0,
                trip_status = 'Completed',
                remaining_distance = 0
            WHERE id = ?
        """, (trip_id,))

        conn.commit()
        conn.close()

        return jsonify({"finished": True})

    # Move to the next coordinate
    index += 1

    latitude, longitude = coordinates[index]

    remaining_coordinates = coordinates[index:]

    remaining_distance = 0

    for i in range(len(remaining_coordinates) - 1):

        lat1, lon1 = remaining_coordinates[i]
        lat2, lon2 = remaining_coordinates[i + 1]

        remaining_distance += calculate_distance(
            lat1, lon1, lat2, lon2
        )

    conn.execute("""
        UPDATE trips
        SET current_latitude = ?,
            current_longitude = ?,
            simulation_index = ?,
            remaining_distance = ?
        WHERE id = ?
    """, (
        latitude,
        longitude,
        index,
        remaining_distance,
        trip_id
    ))

    conn.commit()
    conn.close()

    return jsonify({
        "latitude": latitude,
        "longitude": longitude,
        "finished": False
    })


# Add Bus Location
@app.route("/add_location", methods=["GET", "POST"])
def add_location():

    conn = get_db_connection()

    if request.method == "POST":

        bus_id = request.form["bus_id"]
        city = request.form["city"]
        specific_location = request.form["specific_location"]

        search_name = f"{specific_location}, {city}, Egypt"

        params = urllib.parse.urlencode({
            "q": search_name,
            "format": "jsonv2",
            "limit": 1
        })

        url = "https://nominatim.openstreetmap.org/search?" + params

        req = urllib.request.Request(
            url,
            headers={"User-Agent": "BusManagementSystem/1.0"}
        )

        try:

            with urllib.request.urlopen(req, timeout=15) as response:
                results = json.loads(response.read().decode("utf-8"))

            if not results:
                conn.close()
                return "Location not found. Please try another place name."

            latitude = float(results[0]["lat"])
            longitude = float(results[0]["lon"])

            location_name = f"{specific_location}, {city}"

            existing_location = conn.execute(
                "SELECT id FROM bus_locations WHERE bus_id = ?",
                (bus_id,)
            ).fetchone()

            if existing_location:

                conn.execute("""
                    UPDATE bus_locations
                    SET location_name = ?,
                        latitude = ?,
                        longitude = ?,
                        updated_at = ?
                    WHERE bus_id = ?
                """, (
                    location_name,
                    latitude,
                    longitude,
                    datetime.now().strftime("%Y-%m-%d %H:%M"),
                    bus_id
                ))

            else:

                conn.execute("""
                    INSERT INTO bus_locations
                    (bus_id, location_name, latitude, longitude, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                """, (
                    bus_id,
                    location_name,
                    latitude,
                    longitude,
                    datetime.now().strftime("%Y-%m-%d %H:%M")
                ))

            conn.commit()
            conn.close()

            return redirect(url_for("locations"))

        except Exception as e:

            conn.close()
            return f"Error finding location: {e}"

    buses = conn.execute(
        "SELECT * FROM buses"
    ).fetchall()

    conn.close()

    return render_template(
        "location_form.html",
        buses=buses
    )


# Feedback Page
@app.route("/feedback")
def feedback():

    conn = get_db_connection()

    buses = conn.execute(
        "SELECT * FROM buses"
    ).fetchall()

    conn.close()

    return render_template(
        "feedback_form.html",
        buses=buses
    )


# Add Feedback
@app.route("/add_feedback", methods=["POST"])
def add_feedback():

    bus_id = request.form["bus_id"]
    rating = int(request.form["rating"])
    comment = request.form["comment"]

    conn = get_db_connection()

    conn.execute("""
        INSERT INTO feedback
        (bus_id, rating, comment, created_at)
        VALUES (?, ?, ?, ?)
    """, (
        bus_id,
        rating,
        comment,
        datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ))

    conn.commit()
    conn.close()

    return redirect(url_for("feedback"))


# View All Feedback
@app.route("/feedbacks")
def view_feedbacks():

    conn = get_db_connection()

    feedbacks = conn.execute("""
        SELECT feedback.*, buses.bus_number
        FROM feedback
        LEFT JOIN buses
        ON feedback.bus_id = buses.id
        ORDER BY feedback.id DESC
    """).fetchall()

    conn.close()

    return render_template(
        "feedbacks.html",
        feedbacks=feedbacks
    )


# Search Buses by Destination
@app.route("/search_buses")
def search_buses():

    destination = request.args.get("destination", "").strip()

    if not destination:
        return redirect(url_for("home"))

    conn = get_db_connection()

    search_value = f"%{destination}%"

    results = conn.execute("""
        SELECT DISTINCT
            buses.bus_number,
            buses.plate_number,
            buses.model,
            buses.status,
            routes.route_name,
            routes.start_point,
            routes.end_point,
            crowding.crowding_percentage
        FROM routes

        LEFT JOIN trips
        ON routes.id = trips.route_id

        LEFT JOIN buses
        ON trips.bus_id = buses.id

        LEFT JOIN crowding
        ON buses.id = crowding.bus_id

        WHERE routes.start_point LIKE ?
           OR routes.end_point LIKE ?
           OR routes.route_name LIKE ?
    """, (
        search_value,
        search_value,
        search_value
    )).fetchall()

    conn.close()

    return render_template(
        "search_results.html",
        results=results,
        destination=destination
    )


if __name__ == "__main__":

    init_db()
    app.run(debug=True)