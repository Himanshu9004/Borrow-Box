# Smart Neighborhood Borrowing & Service System

A full-stack web application built with **Flask + MongoDB + HTML/CSS/JS**.

## Features

- Mobile-based registration and OTP login (mock OTP: `5555`)
- Roles: `User` and `Worker`
- Item Borrowing module (within 2 KM radius)
- Professional Worker module (within 10 KM radius)
- Multi-factor matching (distance, rating, price, availability, response time, trust)
- Trust score and smart security deposit logic
- Digital agreement generation for borrowing
- Before/after photo uploads (stored in MongoDB as base64)
- Worker request accept/reject and contact reveal on accept
- Mock live tracking simulation
- Dynamic worker pricing (peak time + demand)
- Analytics dashboard: heatmap, demanded items, busiest workers, trend + demand prediction
- Animated modern responsive UI with glassmorphism and chart visualizations

## Project Structure

- `app.py` - Flask backend, business logic, seed data, API routes
- `templates/` - Jinja2 frontend pages
- `static/css/styles.css` - Animated modern responsive UI
- `static/js/app.js` - Frontend interactions and API integration
- `requirements.txt` - Python dependencies

## MongoDB Collections (Schema Design)

### `users`
- `full_name`, `mobile` (unique), `role`
- `address`, `id_proof_number`
- `location: { lat, lng }`
- `skill_category`, `experience_years` (worker)
- `available`, `rating`, `response_time_minutes`, `base_price`
- trust metrics: `late_returns`, `complaints`, `cancellations`, `on_time_returns`

### `items`
- `name`, `category`, `owner_mobile`
- `price_per_day`, `available`, `rating`, `response_time_minutes`, `trust_score`
- `location: { lat, lng }`

### `borrow_requests`
- `item_id`, `item_name`, `owner_mobile`, `borrower_mobile`
- `return_date`, `deposit`, `status`
- `before_photo`, `after_photo`

### `worker_requests`
- `worker_mobile`, `worker_name`, `user_mobile`
- `problem_description`, `status`, `estimated_price`
- `user_location: { lat, lng }`
- `before_photo`, `after_photo`

### `agreements`
- `borrow_request_id`, `agreement_text`

## API Routes

### Auth & Profile
- `POST /api/register` - register user or worker
- `POST /api/login/request-otp` - mock OTP request
- `POST /api/login/verify-otp` - OTP verification (fixed: 5555)
- `GET /api/profile` - current logged-in profile
- `POST /logout` - logout

### Item Borrowing Module
- `GET /api/items?lat=<>&lng=<>` - nearby items within 2 KM with match score
- `POST /api/items` - add item listing
- `POST /api/borrow/request` - create borrow request + digital agreement
- `POST /api/borrow/complete/<request_id>` - upload after-return photo and complete

### Worker Module
- `GET /api/workers?lat=<>&lng=<>&skill=<>` - nearby workers within 10 KM with score and dynamic price
- `POST /api/worker/request` - send service request
- `GET /api/worker/my-requests` - worker incoming requests
- `POST /api/worker/request/<request_id>/decision` - accept/reject request
- `POST /api/worker/request/<request_id>/complete` - upload after-work photo and complete
- `GET /api/user/my-worker-requests` - user side status + contact on accepted
- `GET /api/tracking/<request_id>` - mock live tracking points

### Analytics
- `GET /api/analytics` - heatmap, most demanded items, busiest workers, trend, AI demand prediction

## Dummy Accounts (Auto Seeded)

### Users
- Rahul Sharma - 1234567890
- Priya Verma - 9876543210
- Aman Singh - 9123456789
- Neha Joshi - 9988776655
- Arjun Mehta - 8899001122

### Workers
- Rakesh Plumber - 9012345678 - Plumbing
- Suresh Electrician - 9023456781 - Electrical
- Mohan Carpenter - 9034567812 - Carpentry
- Deepak AC Technician - 9045678123 - AC Repair
- Vikram Mechanic - 9056781234 - Mechanic

All use OTP: `5555`

## Run Instructions

1. Ensure MongoDB is running locally on `mongodb://localhost:27017`
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Run app:
   ```bash
   python app.py
   ```
4. Open in browser:
   - `http://127.0.0.1:5000`

## Notes

- Input validation is present on both the frontend and backend.
- Role-based API protection is applied through decorators.
- Dummy data and indexes are inserted automatically at startup.

Team Member
Leader/Backend Developer/QA Engineer:- Himanshu Kumawat ||
Git hub:-https://github.com/Himanshu9004     ||
Email:-himanshuk2706@gmail.com 

Frontend Developer/QA Engineer: Sudeep Bajani ||
Git hub:- ||
Email:-

Documentation Lead/QA Engineer:- Hemant Rathor    ||
Git hub:-    ||
Email:-

Database Manager:-Shivam Jangid      ||
Git hub:-https://github.com/shivamjangid-8    ||
Email:-shivamjangidmau@gmail.com


