import base64
import html
import io
import math
import os
import random
import re
from datetime import datetime, timedelta, timezone
from functools import wraps

from bson import ObjectId
from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from PIL import Image, ImageChops, ImageFilter, ImageStat
from pymongo import ASCENDING, MongoClient, ReturnDocument


app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "smart-borrowing-demo-secret")


# MongoDB setup
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
client = MongoClient(MONGO_URI)
db = client["smart_neighborhood_system"]

users_col = db["users"]
items_col = db["items"]
borrow_requests_col = db["borrow_requests"]
worker_requests_col = db["worker_requests"]
agreements_col = db["agreements"]

ERR_LAT_LNG_REQUIRED = "lat and lng are required"
ERR_INVALID_REQUEST_ID = "Invalid request id"
ERR_REQUEST_NOT_FOUND = "Request not found"


def create_indexes():
	"""Create database indexes for uniqueness and query speed."""
	users_col.create_index([("mobile", ASCENDING)], unique=True)
	items_col.create_index([("owner_mobile", ASCENDING)])
	borrow_requests_col.create_index([("borrower_mobile", ASCENDING)])
	worker_requests_col.create_index([("user_mobile", ASCENDING)])


def now_utc():
	return datetime.now(timezone.utc)


def sanitize_text(value: str) -> str:
	"""Basic sanitization for user-provided text fields."""
	if value is None:
		return ""
	return html.escape(value.strip())


def validate_mobile(mobile: str) -> bool:
	return bool(re.fullmatch(r"\d{10}", mobile or ""))


def to_float(value, default=0.0):
	try:
		return float(value)
	except (TypeError, ValueError):
		return default


def decode_base64_image(image_data: str):
	"""Decode a base64 data URL/plain base64 string to PIL image."""
	if not image_data:
		raise ValueError("Image data is empty")

	payload = image_data.split(",", 1)[-1]
	try:
		raw = base64.b64decode(payload)
	except Exception as exc:
		raise ValueError("Invalid base64 image") from exc

	try:
		image = Image.open(io.BytesIO(raw)).convert("RGB")
	except OSError as exc:
		raise ValueError("Invalid image content") from exc

	return image


def analyze_damage_percentage(before_photo: str, after_photo: str):
	"""
	Heuristic image verification for borrow flow.
	Returns a bounded damage percentage and a readable AI verdict.
	"""
	before = decode_base64_image(before_photo).resize((256, 256), Image.Resampling.LANCZOS)
	after = decode_base64_image(after_photo).resize((256, 256), Image.Resampling.LANCZOS)

	# Global visual difference
	diff = ImageChops.difference(before, after)
	mean_diff = sum(ImageStat.Stat(diff).mean) / 3
	pixel_diff_percent = (mean_diff / 255) * 100

	# Structural emphasis using edge maps
	before_edges = before.filter(ImageFilter.FIND_EDGES)
	after_edges = after.filter(ImageFilter.FIND_EDGES)
	edge_diff = ImageChops.difference(before_edges, after_edges)
	edge_mean_diff = sum(ImageStat.Stat(edge_diff).mean) / 3
	edge_diff_percent = (edge_mean_diff / 255) * 100

	# Color histogram drift can indicate stains/paint/major appearance change
	h1 = before.histogram()
	h2 = after.histogram()
	hist_total = sum(max(a, b) for a, b in zip(h1, h2)) or 1
	hist_delta = sum(abs(a - b) for a, b in zip(h1, h2))
	hist_diff_percent = min(100, (hist_delta / hist_total) * 100)

	damage_percent = (
		pixel_diff_percent * 0.45
		+ edge_diff_percent * 0.4
		+ hist_diff_percent * 0.15
	)
	damage_percent = round(max(0, min(100, damage_percent)), 2)

	if damage_percent < 15:
		verdict = "No significant damage detected"
	elif damage_percent < 35:
		verdict = "Minor wear or small visual changes detected"
	elif damage_percent < 60:
		verdict = "Moderate damage likely"
	else:
		verdict = "High damage risk detected"

	return {
		"damage_percent": damage_percent,
		"verdict": verdict,
		"factors": {
			"pixel_diff_percent": round(pixel_diff_percent, 2),
			"edge_diff_percent": round(edge_diff_percent, 2),
			"hist_diff_percent": round(hist_diff_percent, 2),
		},
	}


def haversine_km(lat1, lon1, lat2, lon2):
	"""Calculate distance between two geo points in kilometers."""
	r = 6371
	d_lat = math.radians(lat2 - lat1)
	d_lon = math.radians(lon2 - lon1)
	a = (
		math.sin(d_lat / 2) ** 2
		+ math.cos(math.radians(lat1))
		* math.cos(math.radians(lat2))
		* math.sin(d_lon / 2) ** 2
	)
	c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
	return r * c


def security_deposit(price_per_day):
	"""Dynamic security deposit logic based on price."""
	if price_per_day >= 1500:
		return round(price_per_day * 1.5, 2)
	if price_per_day >= 700:
		return round(price_per_day * 1.0, 2)
	return round(price_per_day * 0.5, 2)


def trust_score(entity):
	"""Trust score based on behavior metrics."""
	late_returns = entity.get("late_returns", 0)
	complaints = entity.get("complaints", 0)
	cancellations = entity.get("cancellations", 0)
	on_time_returns = entity.get("on_time_returns", 0)

	score = 100 - (late_returns * 6) - (complaints * 8) - (cancellations * 5) + (on_time_returns * 3)
	return max(0, min(100, score))


def item_match_score(item, distance_km):
	"""Multi-factor ranking for borrow items."""
	rating = item.get("rating", 3.5)
	price = item.get("price_per_day", 300)
	availability = 1 if item.get("available", True) else 0
	response_time = item.get("response_time_minutes", 30)
	trust = item.get("trust_score", 60)

	distance_factor = max(0, 100 - (distance_km * 35))
	rating_factor = (rating / 5) * 100
	price_factor = max(0, 100 - min(price / 20, 100))
	availability_factor = 100 if availability else 0
	response_factor = max(0, 100 - min(response_time, 100))

	score = (
		distance_factor * 0.25
		+ rating_factor * 0.2
		+ price_factor * 0.15
		+ availability_factor * 0.2
		+ response_factor * 0.1
		+ trust * 0.1
	)
	return round(score, 2)


def worker_match_score(worker, distance_km):
	"""Smart worker ranking algorithm."""
	rating = worker.get("rating", 3.8)
	response_time = worker.get("response_time_minutes", 20)
	availability = 1 if worker.get("available", True) else 0
	base_price = worker.get("base_price", 500)

	dynamic_price = dynamic_worker_price(base_price)
	price_factor = max(0, 100 - min(dynamic_price / 15, 100))
	distance_factor = max(0, 100 - (distance_km * 8))
	rating_factor = (rating / 5) * 100
	response_factor = max(0, 100 - min(response_time, 100))
	availability_factor = 100 if availability else 0

	score = (
		distance_factor * 0.3
		+ rating_factor * 0.25
		+ price_factor * 0.15
		+ availability_factor * 0.2
		+ response_factor * 0.1
	)
	return round(score, 2), dynamic_price


def dynamic_worker_price(base_price):
	"""Dynamic pricing logic based on peak time and demand."""
	hour = datetime.now().hour
	peak_multiplier = 1.25 if hour in {8, 9, 10, 18, 19, 20} else 0.9

	# Demand proxy: accepted requests in last 24h
	day_ago = now_utc() - timedelta(hours=24)
	demand_count = worker_requests_col.count_documents({"status": "accepted", "updated_at": {"$gte": day_ago}})
	demand_multiplier = 1.15 if demand_count > 8 else 0.95

	return round(base_price * peak_multiplier * demand_multiplier, 2)


def recalculate_worker_rating(worker_mobile):
	"""Recalculate worker average rating from all completed+rated requests."""
	rated_requests = list(
		worker_requests_col.find(
			{
				"worker_mobile": worker_mobile,
				"status": "completed",
				"user_rating": {"$exists": True},
			},
			{"user_rating": 1},
		)
	)

	ratings = [to_float(req.get("user_rating"), 0.0) for req in rated_requests if req.get("user_rating") is not None]
	ratings = [r for r in ratings if 1 <= r <= 5]
	if not ratings:
		users_col.update_one(
			{"mobile": worker_mobile, "role": "worker"},
			{"$set": {"rating": 0, "ratings_count": 0, "updated_at": now_utc()}},
		)
		return 0, 0

	avg_rating = round(sum(ratings) / len(ratings), 2)
	users_col.update_one(
		{"mobile": worker_mobile, "role": "worker"},
		{"$set": {"rating": avg_rating, "ratings_count": len(ratings), "updated_at": now_utc()}},
	)
	return avg_rating, len(ratings)


def json_object_id(doc):
	if not doc:
		return doc
	doc["id"] = str(doc.get("_id"))
	doc.pop("_id", None)
	return doc


def require_login(role=None):
	"""Role-based access control decorator."""

	def decorator(fn):
		@wraps(fn)
		def wrapped(*args, **kwargs):
			if "mobile" not in session:
				return jsonify({"error": "Unauthorized"}), 401

			if role and session.get("role") != role:
				return jsonify({"error": "Forbidden for your role"}), 403
			return fn(*args, **kwargs)

		return wrapped

	return decorator


def seed_dummy_data():
	"""Insert required demo users, workers, and sample items on startup."""
	dummy_users = [
		{"full_name": "Rahul Sharma", "mobile": "1234567890", "role": "user"},
		{"full_name": "Priya Verma", "mobile": "9876543210", "role": "user"},
		{"full_name": "Aman Singh", "mobile": "9123456789", "role": "user"},
		{"full_name": "Neha Joshi", "mobile": "9988776655", "role": "user"},
		{"full_name": "Arjun Mehta", "mobile": "8899001122", "role": "user"},
	]

	dummy_workers = [
		{"full_name": "Rakesh Plumber", "mobile": "9012345678", "skill_category": "Plumbing"},
		{"full_name": "Suresh Electrician", "mobile": "9023456781", "skill_category": "Electrical"},
		{"full_name": "Mohan Carpenter", "mobile": "9034567812", "skill_category": "Carpentry"},
		{"full_name": "Deepak AC Technician", "mobile": "9045678123", "skill_category": "AC Repair"},
		{"full_name": "Vikram Mechanic", "mobile": "9056781234", "skill_category": "Mechanic"},
	]

	default_lat, default_lng = 28.6139, 77.2090

	for user in dummy_users:
		if not users_col.find_one({"mobile": user["mobile"]}):
			users_col.insert_one(
				{
					"full_name": user["full_name"],
					"mobile": user["mobile"],
					"role": "user",
					"address": "Demo Address",
					"id_proof_number": "DEMOIDUSER",
					"location": {"lat": default_lat + random.uniform(-0.01, 0.01), "lng": default_lng + random.uniform(-0.01, 0.01)},
					"experience_years": 0,
					"available": True,
					"rating": round(random.uniform(3.8, 4.8), 1),
					"response_time_minutes": random.randint(10, 40),
					"base_price": 0,
					"late_returns": random.randint(0, 2),
					"complaints": random.randint(0, 1),
					"cancellations": random.randint(0, 1),
					"on_time_returns": random.randint(4, 20),
					"created_at": now_utc(),
				}
			)

	for worker in dummy_workers:
		if not users_col.find_one({"mobile": worker["mobile"]}):
			users_col.insert_one(
				{
					"full_name": worker["full_name"],
					"mobile": worker["mobile"],
					"role": "worker",
					"skill_category": worker["skill_category"],
					"experience_years": random.randint(2, 12),
					"address": "Demo Worker Address",
					"id_proof_number": "DEMOIDWORKER",
					"location": {"lat": default_lat + random.uniform(-0.05, 0.05), "lng": default_lng + random.uniform(-0.05, 0.05)},
					"available": True,
					"rating": round(random.uniform(3.9, 4.9), 1),
					"response_time_minutes": random.randint(5, 30),
					"base_price": random.choice([350, 450, 550, 700]),
					"late_returns": 0,
					"complaints": random.randint(0, 1),
					"cancellations": random.randint(0, 1),
					"on_time_returns": random.randint(8, 30),
					"created_at": now_utc(),
				}
			)

	if items_col.count_documents({}) == 0:
		owner_mobiles = [u["mobile"] for u in dummy_users]
		sample_items = [
			("Power Drill", "Tool", 450),
			("Camping Tent", "Outdoor", 900),
			("Ladder", "Utility", 250),
			("Projector", "Electronics", 1200),
			("Bicycle", "Transport", 350),
			("Pressure Washer", "Cleaning", 700),
		]

		for name, category, price in sample_items:
			owner = random.choice(owner_mobiles)
			items_col.insert_one(
				{
					"name": name,
					"category": category,
					"owner_mobile": owner,
					"price_per_day": price,
					"available": True,
					"rating": round(random.uniform(3.7, 4.9), 1),
					"response_time_minutes": random.randint(8, 45),
					"trust_score": round(random.uniform(60, 95), 1),
					"location": {"lat": default_lat + random.uniform(-0.015, 0.015), "lng": default_lng + random.uniform(-0.015, 0.015)},
					"created_at": now_utc(),
				}
			)


@app.route("/", methods=["GET"])
def home():
	if "mobile" in session:
		if session.get("role") == "worker":
			return redirect(url_for("worker_dashboard"))
		return redirect(url_for("user_dashboard"))
	return redirect(url_for("login_page"))


@app.route("/auth", methods=["GET"])
def auth_router():
	"""Single auth router endpoint to keep login/register connected from backend."""
	if "mobile" in session:
		if session.get("role") == "worker":
			return redirect(url_for("worker_dashboard"))
		return redirect(url_for("user_dashboard"))
	return redirect(url_for("login_page"))


@app.route("/login", methods=["GET"])
def login_page():
	if "mobile" in session:
		if session.get("role") == "worker":
			return redirect(url_for("worker_dashboard"))
		return redirect(url_for("user_dashboard"))
	return render_template("login.html")


@app.route("/register", methods=["GET"])
def register_page():
	if "mobile" in session:
		if session.get("role") == "worker":
			return redirect(url_for("worker_dashboard"))
		return redirect(url_for("user_dashboard"))
	return render_template("register.html")


@app.route("/dashboard/user", methods=["GET"])
def user_dashboard():
	if session.get("role") != "user":
		return redirect(url_for("home"))
	return render_template("dashboard_user.html", session_user=session)


@app.route("/dashboard/worker", methods=["GET"])
def worker_dashboard():
	if session.get("role") != "worker":
		return redirect(url_for("home"))
	return render_template("dashboard_worker.html", session_user=session)


@app.route("/logout", methods=["POST"])
def logout():
	session.clear()
	return jsonify({"message": "Logged out"})


@app.route("/api/register", methods=["POST"])
def register():
	data = request.get_json() or {}

	role = sanitize_text(data.get("role", "")).lower()
	full_name = sanitize_text(data.get("full_name", ""))
	mobile = sanitize_text(data.get("mobile", ""))
	address = sanitize_text(data.get("address", ""))
	id_proof_number = sanitize_text(data.get("id_proof_number", ""))
	skill_category = sanitize_text(data.get("skill_category", ""))
	experience_years = to_float(data.get("experience_years", 0))
	lat = to_float(data.get("lat"), None)
	lng = to_float(data.get("lng"), None)

	if role not in {"user", "worker"}:
		return jsonify({"error": "Role must be user or worker"}), 400
	if not all([full_name, mobile, address, id_proof_number]):
		return jsonify({"error": "All mandatory fields are required"}), 400
	if role == "worker" and not all([skill_category, experience_years >= 0]):
		return jsonify({"error": "Worker fields are required"}), 400
	if not validate_mobile(mobile):
		return jsonify({"error": "Mobile number must be exactly 10 digits"}), 400
	if lat is None or lng is None:
		return jsonify({"error": "Live location (lat/lng) is required"}), 400
	if users_col.find_one({"mobile": mobile}):
		return jsonify({"error": "Mobile number already registered"}), 409

	user_doc = {
		"full_name": full_name,
		"mobile": mobile,
		"role": role,
		"address": address,
		"id_proof_number": id_proof_number,
		"location": {"lat": lat, "lng": lng},
		"available": True,
		"rating": 4.0,
		"response_time_minutes": 20,
		"late_returns": 0,
		"complaints": 0,
		"cancellations": 0,
		"on_time_returns": 0,
		"created_at": now_utc(),
	}

	if role == "worker":
		user_doc["skill_category"] = skill_category
		user_doc["experience_years"] = experience_years
		user_doc["base_price"] = 500
	else:
		user_doc["experience_years"] = 0
		user_doc["base_price"] = 0

	users_col.insert_one(user_doc)
	return jsonify({"message": "Registration successful"}), 201


@app.route("/api/login/request-otp", methods=["POST"])
def request_otp():
	data = request.get_json() or {}
	mobile = sanitize_text(data.get("mobile", ""))

	if not validate_mobile(mobile):
		return jsonify({"error": "Invalid mobile number"}), 400
	user = users_col.find_one({"mobile": mobile})
	if not user:
		return jsonify({"error": "Mobile number not found"}), 404

	generated_otp = str(random.randint(1000, 9999))
	expires_at = int((now_utc() + timedelta(minutes=5)).timestamp())

	session["pending_otp_mobile"] = mobile
	session["pending_otp_code"] = generated_otp
	session["pending_otp_expires_at"] = expires_at

	# Demo-mode behavior: show OTP on the same page instead of sending SMS.
	return jsonify(
		{
			"message": "OTP generated successfully",
			"generated_otp": generated_otp,
			"expires_in_seconds": 300,
		}
	)


@app.route("/api/login/verify-otp", methods=["POST"])
def verify_otp():
	data = request.get_json() or {}
	mobile = sanitize_text(data.get("mobile", ""))
	otp = sanitize_text(data.get("otp", ""))

	if not validate_mobile(mobile):
		return jsonify({"error": "Invalid mobile number"}), 400
	user = users_col.find_one({"mobile": mobile})
	if not user:
		return jsonify({"error": "Account not found"}), 404

	stored_mobile = session.get("pending_otp_mobile")
	stored_otp = session.get("pending_otp_code")
	expires_at = session.get("pending_otp_expires_at")

	if not stored_mobile or not stored_otp or not expires_at:
		return jsonify({"error": "OTP not requested. Please request OTP first."}), 400
	if stored_mobile != mobile:
		return jsonify({"error": "OTP requested for a different mobile number"}), 400
	if int(now_utc().timestamp()) > int(expires_at):
		session.pop("pending_otp_mobile", None)
		session.pop("pending_otp_code", None)
		session.pop("pending_otp_expires_at", None)
		return jsonify({"error": "OTP expired. Please request a new OTP."}), 401
	if otp != stored_otp:
		return jsonify({"error": "Invalid OTP"}), 401

	session.pop("pending_otp_mobile", None)
	session.pop("pending_otp_code", None)
	session.pop("pending_otp_expires_at", None)

	session["mobile"] = user["mobile"]
	session["role"] = user["role"]
	session["full_name"] = user["full_name"]

	return jsonify(
		{
			"message": "Login successful",
			"role": user["role"],
			"redirect": "/dashboard/worker" if user["role"] == "worker" else "/dashboard/user",
		}
	)


@app.route("/api/profile", methods=["GET"])
@require_login()
def profile():
	user = users_col.find_one({"mobile": session.get("mobile")})
	if not user:
		return jsonify({"error": "User not found"}), 404

	user["trust_score"] = trust_score(user)
	return jsonify(json_object_id(user))


@app.route("/api/items", methods=["GET"])
@require_login("user")
def list_items():
	lat = to_float(request.args.get("lat"), None)
	lng = to_float(request.args.get("lng"), None)
	if lat is None or lng is None:
		return jsonify({"error": ERR_LAT_LNG_REQUIRED}), 400

	items = []
	for item in items_col.find({"available": True, "owner_mobile": {"$ne": session["mobile"]}}):
		location = item.get("location", {})
		item_lat = location.get("lat")
		item_lng = location.get("lng")
		if item_lat is None or item_lng is None:
			continue

		distance = haversine_km(lat, lng, item_lat, item_lng)
		if distance <= 2.0:
			score = item_match_score(item, distance)
			item["distance_km"] = round(distance, 2)
			item["match_score"] = score
			item["security_deposit"] = security_deposit(item.get("price_per_day", 0))
			items.append(json_object_id(item))

	items.sort(key=lambda x: (-x["match_score"], x["distance_km"]))
	return jsonify(items)


@app.route("/api/items", methods=["POST"])
@require_login("user")
def create_item():
	data = request.get_json() or {}
	name = sanitize_text(data.get("name", ""))
	category = sanitize_text(data.get("category", ""))
	description = sanitize_text(data.get("description", ""))
	item_condition = sanitize_text(data.get("item_condition", ""))
	price_per_day = to_float(data.get("price_per_day"), None)
	lat = to_float(data.get("lat"), None)
	lng = to_float(data.get("lng"), None)
	item_image = sanitize_text(data.get("item_image", ""))

	if not all([name, category, item_image]) or price_per_day is None:
		return jsonify({"error": "name, category, price_per_day and item_image are required"}), 400
	if lat is None or lng is None:
		return jsonify({"error": ERR_LAT_LNG_REQUIRED}), 400

	try:
		base64.b64decode(item_image.split(",")[-1])
	except Exception:
		return jsonify({"error": "Invalid image format for item_image"}), 400

	item_doc = {
		"name": name,
		"category": category,
		"description": description,
		"item_condition": item_condition,
		"item_image": item_image,
		"owner_mobile": session["mobile"],
		"owner_name": session.get("full_name", ""),
		"price_per_day": price_per_day,
		"available": True,
		"rating": 4.0,
		"response_time_minutes": random.randint(10, 30),
		"trust_score": trust_score(users_col.find_one({"mobile": session["mobile"]}) or {}),
		"location": {"lat": lat, "lng": lng},
		"created_at": now_utc(),
	}
	inserted = items_col.insert_one(item_doc)
	item_doc["_id"] = inserted.inserted_id
	return jsonify(json_object_id(item_doc)), 201


@app.route("/api/items/mine", methods=["GET"])
@require_login("user")
def list_my_items():
	docs = [json_object_id(doc) for doc in items_col.find({"owner_mobile": session["mobile"]}).sort("created_at", -1)]
	return jsonify(docs)


@app.route("/api/items/<item_id>", methods=["DELETE"])
@require_login("user")
def delete_my_item(item_id):
	try:
		item = items_col.find_one({"_id": ObjectId(item_id), "owner_mobile": session["mobile"]})
	except Exception:
		return jsonify({"error": "Invalid item id"}), 400

	if not item:
		return jsonify({"error": "Item not found or not owned by you"}), 404

	active_borrow = borrow_requests_col.find_one(
		{"item_id": item_id, "status": {"$in": ["pending"]}},
		{"_id": 1},
	)
	if active_borrow:
		return jsonify({"error": "Item has an active borrow request and cannot be deleted"}), 409

	items_col.delete_one({"_id": ObjectId(item_id), "owner_mobile": session["mobile"]})
	return jsonify({"message": "Item deleted successfully"})


@app.route("/api/borrow/request", methods=["POST"])
@require_login("user")
def create_borrow_request():
	data = request.get_json() or {}
	item_id = sanitize_text(data.get("item_id", ""))
	return_date = sanitize_text(data.get("return_date", ""))
	before_photo = sanitize_text(data.get("before_photo", ""))

	if not all([item_id, return_date, before_photo]):
		return jsonify({"error": "item_id, return_date and before_photo are required"}), 400

	try:
		item = items_col.find_one_and_update(
			{"_id": ObjectId(item_id), "available": True},
			{"$set": {"available": False, "updated_at": now_utc()}},
			return_document=ReturnDocument.BEFORE,
		)
	except Exception:
		return jsonify({"error": "Invalid item id"}), 400

	if not item:
		return jsonify({"error": "Item not found or unavailable"}), 404

	# Validate base64 photo payload for demo-level data consistency.
	try:
		base64.b64decode(before_photo.split(",")[-1])
	except Exception:
		return jsonify({"error": "Invalid image format for before_photo"}), 400

	deposit = security_deposit(item.get("price_per_day", 0))
	request_doc = {
		"item_id": str(item["_id"]),
		"item_name": item.get("name"),
		"owner_mobile": item.get("owner_mobile"),
		"borrower_mobile": session["mobile"],
		"return_date": return_date,
		"deposit": deposit,
		"status": "pending",
		"before_photo": before_photo,
		"after_photo": "",
		"damage_analysis": {
			"damage_percent": 0,
			"verdict": "Pending completion",
			"factors": {},
			"analyzed_at": None,
		},
		"buy_chat_enabled": False,
		"buy_chat_enabled_at": None,
		"chat_messages": [],
		"created_at": now_utc(),
		"updated_at": now_utc(),
	}
	inserted = borrow_requests_col.insert_one(request_doc)
	request_doc["_id"] = inserted.inserted_id

	agreement_text = (
		f"Digital Agreement\n"
		f"Borrower: {session['mobile']}\n"
		f"Owner: {item.get('owner_mobile')}\n"
		f"Item: {item.get('name')}\n"
		f"Return Date: {return_date}\n"
		f"Security Deposit: ₹{deposit}\n"
		"Damage Policy: Borrower is responsible for any damage beyond normal wear and tear.\n"
	)

	agreements_col.insert_one(
		{
			"borrow_request_id": str(inserted.inserted_id),
			"agreement_text": agreement_text,
			"created_at": now_utc(),
		}
	)

	return jsonify({"message": "Borrow request created", "request": json_object_id(request_doc), "agreement": agreement_text}), 201


@app.route("/api/borrow/complete/<request_id>", methods=["POST"])
@require_login("user")
def complete_borrow_request(request_id):
	data = request.get_json() or {}
	after_photo = sanitize_text(data.get("after_photo", ""))
	if not after_photo:
		return jsonify({"error": "after_photo is required"}), 400

	try:
		base64.b64decode(after_photo.split(",")[-1])
	except Exception:
		return jsonify({"error": "Invalid image format for after_photo"}), 400

	try:
		doc = borrow_requests_col.find_one({"_id": ObjectId(request_id), "borrower_mobile": session["mobile"]})
	except Exception:
		return jsonify({"error": "Invalid request id"}), 400

	if not doc:
		return jsonify({"error": "Borrow request not found"}), 404

	before_photo = doc.get("before_photo", "")
	if not before_photo:
		return jsonify({"error": "before_photo missing in request. Cannot run damage analysis."}), 400

	try:
		damage = analyze_damage_percentage(before_photo, after_photo)
	except ValueError as exc:
		return jsonify({"error": f"Image analysis failed: {str(exc)}"}), 400

	borrow_requests_col.update_one(
		{"_id": ObjectId(request_id)},
		{
			"$set": {
				"after_photo": after_photo,
				"status": "completed",
				"damage_analysis": {
					"damage_percent": damage["damage_percent"],
					"verdict": damage["verdict"],
					"factors": damage["factors"],
					"analyzed_at": now_utc(),
				},
				"updated_at": now_utc(),
			}
		},
	)

	try:
		items_col.update_one(
			{"_id": ObjectId(doc.get("item_id"))},
			{"$set": {"available": True, "updated_at": now_utc()}},
		)
	except Exception:
		pass

	return jsonify(
		{
			"message": "Borrow request completed with AI image verification",
			"damage_percent": damage["damage_percent"],
			"damage_verdict": damage["verdict"],
			"damage_factors": damage["factors"],
		}
	)


@app.route("/api/borrow/requests", methods=["GET"])
@require_login("user")
def list_borrow_requests_for_user():
	"""Borrower and owner both can view before/after photos + damage analysis."""
	mobile = session["mobile"]
	query = {"$or": [{"borrower_mobile": mobile}, {"owner_mobile": mobile}]}

	results = []
	for doc in borrow_requests_col.find(query).sort("created_at", -1):
		viewer_type = "borrower" if doc.get("borrower_mobile") == mobile else "owner"
		owner = users_col.find_one({"mobile": doc.get("owner_mobile")}, {"full_name": 1, "mobile": 1}) or {}
		borrower = users_col.find_one({"mobile": doc.get("borrower_mobile")}, {"full_name": 1, "mobile": 1}) or {}

		doc["viewer_type"] = viewer_type
		doc["owner_name"] = owner.get("full_name", "Unknown")
		doc["borrower_name"] = borrower.get("full_name", "Unknown")
		doc["damage_analysis"] = doc.get("damage_analysis") or {
			"damage_percent": 0,
			"verdict": "Pending completion",
			"factors": {},
			"analyzed_at": None,
		}
		doc["buy_chat_enabled"] = bool(doc.get("buy_chat_enabled", False))
		doc["chat_messages"] = doc.get("chat_messages") if isinstance(doc.get("chat_messages"), list) else []

		agreement = agreements_col.find_one({"borrow_request_id": str(doc.get("_id"))}, {"agreement_text": 1})
		doc["agreement_text"] = agreement.get("agreement_text", "") if agreement else ""

		results.append(json_object_id(doc))

	return jsonify(results)


@app.route("/api/borrow/request/<request_id>/buy-chat/enable", methods=["POST"])
@require_login("user")
def enable_buy_chat(request_id):
	try:
		doc = borrow_requests_col.find_one({"_id": ObjectId(request_id)})
	except Exception:
		return jsonify({"error": ERR_INVALID_REQUEST_ID}), 400

	if not doc:
		return jsonify({"error": ERR_REQUEST_NOT_FOUND}), 404
	if session["mobile"] != doc.get("owner_mobile"):
		return jsonify({"error": "Only lender can enable buy chat"}), 403

	borrow_requests_col.update_one(
		{"_id": ObjectId(request_id)},
		{"$set": {"buy_chat_enabled": True, "buy_chat_enabled_at": now_utc(), "updated_at": now_utc()}},
	)
	return jsonify({"message": "Buy chat enabled for this rental"})


@app.route("/api/borrow/request/<request_id>/chat", methods=["GET"])
@require_login("user")
def get_borrow_chat(request_id):
	try:
		doc = borrow_requests_col.find_one(
			{
				"_id": ObjectId(request_id),
				"$or": [
					{"owner_mobile": session["mobile"]},
					{"borrower_mobile": session["mobile"]},
				],
			},
			{"buy_chat_enabled": 1, "chat_messages": 1},
		)
	except Exception:
		return jsonify({"error": ERR_INVALID_REQUEST_ID}), 400

	if not doc:
		return jsonify({"error": ERR_REQUEST_NOT_FOUND}), 404

	return jsonify(
		{
			"buy_chat_enabled": bool(doc.get("buy_chat_enabled", False)),
			"messages": doc.get("chat_messages") if isinstance(doc.get("chat_messages"), list) else [],
		}
	)


@app.route("/api/borrow/request/<request_id>/chat", methods=["POST"])
@require_login("user")
def send_borrow_chat_message(request_id):
	data = request.get_json() or {}
	message = sanitize_text(data.get("message", ""))
	if not message:
		return jsonify({"error": "message is required"}), 400

	try:
		doc = borrow_requests_col.find_one(
			{
				"_id": ObjectId(request_id),
				"$or": [
					{"owner_mobile": session["mobile"]},
					{"borrower_mobile": session["mobile"]},
				],
			}
		)
	except Exception:
		return jsonify({"error": ERR_INVALID_REQUEST_ID}), 400

	if not doc:
		return jsonify({"error": ERR_REQUEST_NOT_FOUND}), 404
	if not doc.get("buy_chat_enabled"):
		return jsonify({"error": "Buy chat is not enabled by lender"}), 403

	message_doc = {
		"sender_mobile": session["mobile"],
		"sender_role": "owner" if session["mobile"] == doc.get("owner_mobile") else "borrower",
		"message": message,
		"ts": int(now_utc().timestamp()),
	}

	borrow_requests_col.update_one(
		{"_id": ObjectId(request_id)},
		{
			"$push": {"chat_messages": {"$each": [message_doc], "$slice": -200}},
			"$set": {"updated_at": now_utc()},
		},
	)

	return jsonify({"message": "Message sent", "chat": message_doc})


@app.route("/api/workers", methods=["GET"])
@require_login("user")
def list_workers():
	lat = to_float(request.args.get("lat"), None)
	lng = to_float(request.args.get("lng"), None)
	skill = sanitize_text(request.args.get("skill", "")).lower()

	if lat is None or lng is None:
		return jsonify({"error": ERR_LAT_LNG_REQUIRED}), 400

	workers = []
	query = {"role": "worker", "available": True}
	if skill:
		query["skill_category"] = {"$regex": f"^{re.escape(skill)}$", "$options": "i"}

	for worker in users_col.find(query):
		location = worker.get("location", {})
		w_lat = location.get("lat")
		w_lng = location.get("lng")
		if w_lat is None or w_lng is None:
			continue

		distance = haversine_km(lat, lng, w_lat, w_lng)
		if distance <= 10.0:
			score, dynamic_price = worker_match_score(worker, distance)
			worker["distance_km"] = round(distance, 2)
			worker["match_score"] = score
			worker["dynamic_price"] = dynamic_price
			worker["trust_score"] = trust_score(worker)
			workers.append(json_object_id(worker))

	workers.sort(key=lambda x: (-x["match_score"], x["distance_km"]))
	return jsonify(workers)


@app.route("/api/worker/request", methods=["POST"])
@require_login("user")
def create_worker_request():
	data = request.get_json() or {}
	worker_mobile = sanitize_text(data.get("worker_mobile", ""))
	problem_description = sanitize_text(data.get("problem_description", ""))
	user_lat = to_float(data.get("lat"), None)
	user_lng = to_float(data.get("lng"), None)
	before_photo = sanitize_text(data.get("before_photo", ""))

	if not all([worker_mobile, problem_description, before_photo]):
		return jsonify({"error": "worker_mobile, problem_description and before_photo are required"}), 400
	if user_lat is None or user_lng is None:
		return jsonify({"error": "lat/lng required"}), 400

	worker = users_col.find_one({"mobile": worker_mobile, "role": "worker"})
	if not worker:
		return jsonify({"error": "Worker not found"}), 404

	worker_loc = worker.get("location", {})
	worker_lat = to_float(worker_loc.get("lat"), 0.0)
	worker_lng = to_float(worker_loc.get("lng"), 0.0)
	initial_tracking_point = {
		"lat": round(worker_lat, 6),
		"lng": round(worker_lng, 6),
		"ts": int(now_utc().timestamp()),
	}

	dynamic_price = dynamic_worker_price(worker.get("base_price", 500))
	request_doc = {
		"worker_mobile": worker_mobile,
		"worker_name": worker.get("full_name"),
		"user_mobile": session["mobile"],
		"problem_description": problem_description,
		"status": "pending",
		"completion_otp": "",
		"completion_otp_expires_at": 0,
		"user_rating": None,
		"rating_comment": "",
		"rated_at": None,
		"user_location": {"lat": user_lat, "lng": user_lng},
		"estimated_price": dynamic_price,
		"before_photo": before_photo,
		"after_photo": "",
		"current_worker_location": {"lat": round(worker_lat, 6), "lng": round(worker_lng, 6)},
		"tracking_points": [initial_tracking_point],
		"created_at": now_utc(),
		"updated_at": now_utc(),
	}
	inserted = worker_requests_col.insert_one(request_doc)
	request_doc["_id"] = inserted.inserted_id
	return jsonify({"message": "Worker request sent", "request": json_object_id(request_doc)}), 201


@app.route("/api/worker/my-requests", methods=["GET"])
@require_login("worker")
def worker_my_requests():
	docs = [json_object_id(doc) for doc in worker_requests_col.find({"worker_mobile": session["mobile"]}).sort("created_at", -1)]
	return jsonify(docs)


@app.route("/api/worker/request/<request_id>/decision", methods=["POST"])
@require_login("worker")
def worker_decision(request_id):
	data = request.get_json() or {}
	decision = sanitize_text(data.get("decision", "")).lower()

	if decision not in {"accepted", "rejected"}:
		return jsonify({"error": "decision must be accepted or rejected"}), 400

	try:
		doc = worker_requests_col.find_one({"_id": ObjectId(request_id), "worker_mobile": session["mobile"]})
	except Exception:
		return jsonify({"error": ERR_INVALID_REQUEST_ID}), 400
	if not doc:
		return jsonify({"error": ERR_REQUEST_NOT_FOUND}), 404

	worker_doc = users_col.find_one({"mobile": session["mobile"], "role": "worker"}) or {}
	point = {
		"lat": to_float(worker_doc.get("location", {}).get("lat"), 0.0),
		"lng": to_float(worker_doc.get("location", {}).get("lng"), 0.0),
		"ts": int(now_utc().timestamp()),
	}

	set_payload = {"status": decision, "updated_at": now_utc()}
	response_payload = {"message": f"Request {decision}"}

	if decision == "accepted":
		completion_otp = str(random.randint(1000, 9999))
		set_payload["completion_otp"] = completion_otp
		set_payload["completion_otp_expires_at"] = int((now_utc() + timedelta(hours=6)).timestamp())
		response_payload["completion_otp_generated"] = True
	else:
		set_payload["completion_otp"] = ""
		set_payload["completion_otp_expires_at"] = 0

	worker_requests_col.update_one(
		{"_id": ObjectId(request_id)},
		{
			"$set": set_payload,
			"$push": {"tracking_points": point},
		},
	)
	return jsonify(response_payload)


@app.route("/api/worker/request/<request_id>/location", methods=["POST"])
@require_login("worker")
def worker_update_location(request_id):
	data = request.get_json() or {}
	lat = to_float(data.get("lat"), None)
	lng = to_float(data.get("lng"), None)

	if lat is None or lng is None:
		return jsonify({"error": ERR_LAT_LNG_REQUIRED}), 400

	try:
		doc = worker_requests_col.find_one({"_id": ObjectId(request_id), "worker_mobile": session["mobile"]})
	except Exception:
		return jsonify({"error": ERR_INVALID_REQUEST_ID}), 400

	if not doc:
		return jsonify({"error": ERR_REQUEST_NOT_FOUND}), 404
	if doc.get("status") not in {"accepted", "pending"}:
		return jsonify({"error": "Location can only be updated for pending/accepted requests"}), 400

	point = {"lat": round(lat, 6), "lng": round(lng, 6), "ts": int(now_utc().timestamp())}

	worker_requests_col.update_one(
		{"_id": ObjectId(request_id)},
		{
			"$set": {
				"current_worker_location": {"lat": point["lat"], "lng": point["lng"]},
				"updated_at": now_utc(),
			},
			"$push": {"tracking_points": {"$each": [point], "$slice": -120}},
		},
	)

	users_col.update_one(
		{"mobile": session["mobile"], "role": "worker"},
		{"$set": {"location": {"lat": point["lat"], "lng": point["lng"]}, "updated_at": now_utc()}},
	)

	return jsonify({"message": "Location updated", "point": point})


@app.route("/api/worker/request/<request_id>/complete", methods=["POST"])
@require_login("worker")
def worker_complete_request(request_id):
	data = request.get_json() or {}
	after_photo = sanitize_text(data.get("after_photo", ""))
	completion_otp = sanitize_text(data.get("completion_otp", ""))
	if not after_photo:
		return jsonify({"error": "after_photo is required"}), 400
	if not completion_otp:
		return jsonify({"error": "completion_otp is required"}), 400

	try:
		doc = worker_requests_col.find_one({"_id": ObjectId(request_id), "worker_mobile": session["mobile"]})
	except Exception:
		return jsonify({"error": ERR_INVALID_REQUEST_ID}), 400
	if not doc:
		return jsonify({"error": ERR_REQUEST_NOT_FOUND}), 404
	if doc.get("status") != "accepted":
		return jsonify({"error": "Work can only be completed after acceptance"}), 400
	if completion_otp != sanitize_text(doc.get("completion_otp", "")):
		return jsonify({"error": "Invalid completion OTP"}), 401
	if int(now_utc().timestamp()) > int(doc.get("completion_otp_expires_at", 0)):
		return jsonify({"error": "Completion OTP expired. Ask user for new acceptance flow."}), 401

	worker_requests_col.update_one(
		{"_id": ObjectId(request_id)},
		{
			"$set": {
				"after_photo": after_photo,
				"status": "completed",
				"completion_otp": "",
				"completion_otp_expires_at": 0,
				"updated_at": now_utc(),
			}
		},
	)
	return jsonify({"message": "Work marked completed. Waiting for user rating."})


@app.route("/api/user/my-worker-requests", methods=["GET"])
@require_login("user")
def user_worker_requests():
	docs = []
	for doc in worker_requests_col.find({"user_mobile": session["mobile"]}).sort("created_at", -1):
		if doc.get("status") in {"accepted", "completed"}:
			worker = users_col.find_one({"mobile": doc.get("worker_mobile")})
			doc["worker_contact"] = worker.get("mobile") if worker else "N/A"
		if doc.get("status") == "accepted":
			doc["completion_otp_for_user"] = doc.get("completion_otp", "")
		docs.append(json_object_id(doc))
	return jsonify(docs)


@app.route("/api/worker/request/<request_id>/rate", methods=["POST"])
@require_login("user")
def rate_worker(request_id):
	data = request.get_json() or {}
	rating = to_float(data.get("rating"), None)
	rating_comment = sanitize_text(data.get("rating_comment", ""))

	if rating is None:
		return jsonify({"error": "rating is required"}), 400
	if rating < 1 or rating > 5:
		return jsonify({"error": "rating must be between 1 and 5"}), 400

	try:
		doc = worker_requests_col.find_one({"_id": ObjectId(request_id), "user_mobile": session["mobile"]})
	except Exception:
		return jsonify({"error": ERR_INVALID_REQUEST_ID}), 400

	if not doc:
		return jsonify({"error": ERR_REQUEST_NOT_FOUND}), 404
	if doc.get("status") != "completed":
		return jsonify({"error": "You can rate only after work is completed"}), 400
	if doc.get("user_rating") is not None:
		return jsonify({"error": "Rating already submitted for this request"}), 409

	worker_requests_col.update_one(
		{"_id": ObjectId(request_id)},
		{
			"$set": {
				"user_rating": round(rating, 1),
				"rating_comment": rating_comment,
				"rated_at": now_utc(),
				"updated_at": now_utc(),
			}
		},
	)

	avg_rating, ratings_count = recalculate_worker_rating(doc.get("worker_mobile"))
	return jsonify(
		{
			"message": "Rating submitted successfully",
			"worker_avg_rating": avg_rating,
			"worker_ratings_count": ratings_count,
		}
	)


@app.route("/api/tracking/<request_id>", methods=["GET"])
@require_login()
def mock_tracking(request_id):
	"""Return live worker tracking points for a request."""
	try:
		req_doc = worker_requests_col.find_one({"_id": ObjectId(request_id)})
	except Exception:
		return jsonify({"error": ERR_INVALID_REQUEST_ID}), 400

	if not req_doc:
		return jsonify({"error": ERR_REQUEST_NOT_FOUND}), 404

	worker = users_col.find_one({"mobile": req_doc.get("worker_mobile")})
	if not worker:
		return jsonify({"error": "Worker not found"}), 404

	worker_loc = worker.get("location", {})
	user_loc = req_doc.get("user_location", {})
	w_lat, w_lng = worker_loc.get("lat", 0), worker_loc.get("lng", 0)
	u_lat, u_lng = user_loc.get("lat", 0), user_loc.get("lng", 0)

	live_points = req_doc.get("tracking_points", [])
	if not isinstance(live_points, list):
		live_points = []

	if not live_points:
		live_points = [
			{
				"lat": round(to_float(w_lat, 0.0), 6),
				"lng": round(to_float(w_lng, 0.0), 6),
				"ts": int(now_utc().timestamp()),
			}
		]

	last_point = live_points[-1]
	remaining_distance = haversine_km(
		to_float(last_point.get("lat"), 0.0),
		to_float(last_point.get("lng"), 0.0),
		to_float(u_lat, 0.0),
		to_float(u_lng, 0.0),
	)
	eta_minutes = max(1, int(round((remaining_distance / 0.35) * 6)))

	return jsonify(
		{
			"route": live_points,
			"status": req_doc.get("status"),
			"current_worker_location": req_doc.get("current_worker_location") or {"lat": w_lat, "lng": w_lng},
			"user_location": user_loc,
			"eta_minutes": eta_minutes,
			"refresh_seconds": 10,
		}
	)


@app.route("/api/analytics", methods=["GET"])
@require_login()
def analytics():
	"""Demand heatmap + basic AI demand prediction output."""
	demand_events = list(borrow_requests_col.find({}, {"item_name": 1, "created_at": 1}))
	worker_events = list(worker_requests_col.find({}, {"worker_name": 1, "created_at": 1, "user_location": 1}))

	area_heatmap = {}
	for event in worker_events:
		loc = event.get("user_location", {})
		lat, lng = loc.get("lat"), loc.get("lng")
		if lat is None or lng is None:
			continue
		area_key = f"{round(lat, 2)}, {round(lng, 2)}"
		area_heatmap[area_key] = area_heatmap.get(area_key, 0) + 1

	# Most demanded items
	item_count = {}
	for event in demand_events:
		name = event.get("item_name", "Unknown")
		item_count[name] = item_count.get(name, 0) + 1

	# Busiest workers
	worker_count = {}
	for event in worker_events:
		worker_name = event.get("worker_name", "Unknown")
		worker_count[worker_name] = worker_count.get(worker_name, 0) + 1

	# Basic ML-like demand prediction using linear trend on last 7 days
	today = now_utc().date()
	daily_counts = []
	for i in range(7):
		day = today - timedelta(days=6 - i)
		next_day = day + timedelta(days=1)
		count = borrow_requests_col.count_documents(
			{
				"created_at": {
					"$gte": datetime.combine(day, datetime.min.time()),
					"$lt": datetime.combine(next_day, datetime.min.time()),
				}
			}
		)
		daily_counts.append(count)

	x_values = list(range(7))
	y_values = daily_counts
	avg_x = sum(x_values) / 7
	avg_y = sum(y_values) / 7 if y_values else 0

	numerator = sum((x - avg_x) * (y - avg_y) for x, y in zip(x_values, y_values))
	denominator = sum((x - avg_x) ** 2 for x in x_values) or 1
	slope = numerator / denominator
	intercept = avg_y - slope * avg_x
	next_day_prediction = max(0, round(intercept + slope * 7, 2))

	return jsonify(
		{
			"heatmap": area_heatmap,
			"most_demanded_items": sorted(item_count.items(), key=lambda x: x[1], reverse=True)[:5],
			"busiest_workers": sorted(worker_count.items(), key=lambda x: x[1], reverse=True)[:5],
			"daily_borrow_counts": daily_counts,
			"predicted_next_day_demand": next_day_prediction,
		}
	)
create_indexes()
seed_dummy_data()
if __name__ == "__main__":
	app.run(debug=True)