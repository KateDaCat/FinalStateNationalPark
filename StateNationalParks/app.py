from flask import Flask, render_template, request, redirect, session, flash, jsonify, json
from models.AuthManager import AuthManager
from controllers.SystemController import SystemController
from models.Ticket import Ticket
from models.Merchandise import Merchandise
from models.Order import Order
from models.Receipt import Receipt
from models.Payment import Payment
from datetime import datetime, date
import os

app = Flask(__name__)
app.secret_key = "secret123"

auth = AuthManager()
system = SystemController()

# ============================================
# HOMEPAGE
# ============================================
@app.route("/")
def homepage():
    return render_template("homepage.html")

# ============================================
# SIGN IN  
# ============================================
@app.route("/signin", methods=["GET", "POST"])
def signin():
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]

        user = auth.authenticate(username, password)

        if user:
            session["userID"] = user.userID
            session["username"] = user.username
            session["isAdmin"] = user.isAdmin

            flash("Sign-in successful! Welcome back 👋", "success")
            return redirect("/")   

        return render_template("signin.html", error="Invalid username or password")

    return render_template("signin.html")

# ============================================
# SIGN UP 
# ============================================
@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form["username"]
        email = request.form["email"]
        fullName = request.form["fullName"]
        password = request.form["password"]

        # 1. Check duplicates
        for u in auth.users:
            if u.username == username:
                return render_template("signup.html", error="Username already exists")
            if u.email == email:
                return render_template("signup.html", error="Email already exists")

        # 2. Create new user
        userID = f"U{len(auth.users)+1}"

        from models.Customer import Customer
        customer = Customer(userID, username, password, email, fullName, "Adult")

        auth.registerUser(customer)

        flash("Account created successfully! You are now signed in 🎉", "success")
        return redirect("/signin")

    return render_template("signup.html")

# ============================================
# SIGNOUT 
# ============================================
@app.route("/signout")
def logout():
    session.clear()
    return redirect("/")

# ============================================
# PROFILE 
# ============================================
@app.route("/profile")
def profile():
    if "username" not in session:
        return redirect("/signin")

  # Get current logged in user object
    currentUser = next(u for u in auth.users if u.userID == session["userID"])
    
    return render_template(
        "profile.html",
        fullName=currentUser.fullName,
        email=currentUser.email,
        username=currentUser.username
    )

# ============================================
# MERCHANDISE 
# ============================================
@app.route("/merchandise")
def merchandise():
    return render_template("merchandise.html")

# ============================================
# TICKET
# ============================================
@app.route("/purchase_ticket", methods=["POST"])
def purchase_ticket():
    # must be logged in
    if "userID" not in session:
        return redirect("/signin")

    currentUser = next(u for u in auth.users if u.userID == session["userID"])

    park_name = request.form.get("park")
    date_str  = request.form.get("date")
    time_str = request.form.get("time")
    adults    = int(request.form.get("adults", 0) or 0)
    kids      = int(request.form.get("kids", 0) or 0)

    # ----------------------------
    # FIX 1: ensure date exists
    # ----------------------------
    if not date_str or date_str.strip() == "":
        flash("Please select a visit date.", "error")
        return redirect("/")

    # ----------------------------
    # FIX 2: ensure time exists (fallback OK)
    # ----------------------------
    if not time_str or time_str.strip() == "":
        time_str = "00:00"

    # ----------------------------
    # FIX 3: safe datetime parse
    # ----------------------------
    from datetime import datetime
    visit_datetime = datetime.strptime(
        f"{date_str} {time_str}",
        "%Y-%m-%d %H:%M"
    )

    ticket_data = {
    "parkName": park_name,
    "visitDate": visit_datetime.date(),
    "visitTime": time_str,  # ← NEW
    "adults": adults,
    "kids": kids
}

    try:
        order = system.purchaseTicket(currentUser, ticket_data)
        flash(f"Ticket purchase successful! Order ID: {order.orderID}", "success")
    except ValueError as e:
        flash(str(e), "error")

    return redirect("/#my-orders")

# ============================================
# Return orders to orders.json
# ============================================
@app.route("/api/orders")
def api_orders():
    if "userID" not in session:
        return jsonify({"error": "not logged in"}), 401

    user_id = session["userID"]
    username = session["username"]

    user_orders = sorted(
        [o for o in system.orderList if o.customerID == user_id],
        key=lambda o: o.orderDate,
        reverse=True     
    )

    result = []
    for o in user_orders:

        # find payment & receipt for this order
        pay = next((p for p in system.paymentList if p.orderID == o.orderID), None)
        rec = next((r for r in system.receiptList if r.orderID == o.orderID), None)

        items_payload = []
        for i in o.items:

            if isinstance(i, Ticket):
                items_payload.append({
                    "type": "ticket",
                    "name": f"{i.parkName} · {i.ticketName} ticket",
                    "parkName": i.parkName,
                    "ticketType": i.ticketName,
                    "visitDate": i.visitDate.isoformat(),
                    "visitTime": i.visitTime,
                    "quantity": i.quantity,
                    "unitPrice": i.unitPrice,
                    "subtotal": i.calculateSubtotal()
                })

            else:  # Merchandise
                items_payload.append({
                    "type": "merch",
                    "name": i.name,
                    "category": i.category,
                    "quantity": i.quantity,
                    "unitPrice": i.unitPrice,
                    "subtotal": i.calculateSubtotal()
                })

        result.append({
            "orderID": o.orderID,
            "orderDate": o.orderDate.isoformat(),
            "status": o.status,
            "total": o.calculateTotal(),

            "paymentID": pay.paymentID if pay else None,
            "receiptID": rec.receiptID if rec else None,
            "customerID": o.customerID,
            "customerName": username,
            "customerType": "Park Visitor",

            "items": items_payload
        })

    return jsonify({"orders": result})

# ============================================
# COMBINED CHECKOUT (tickets + merchandise)
# ============================================
@app.route("/checkout", methods=["POST"])
def checkout():
    if "userID" not in session:
        return jsonify({"error": "not logged in"}), 401

    data = request.get_json()
    if not data or not isinstance(data, list):
        return jsonify({"error": "invalid payload"}), 400

    currentUser = next(u for u in auth.users if u.userID == session["userID"])

    # Create order
    orderID = system._next_order_id()
    order = Order(orderID, currentUser.userID, datetime.now(), "completed")

    for item in data:
        # ---------------------
        # TICKET ITEM
        # ---------------------
        if item["category"] == "Ticket":
            t_id = system._next_ticket_id()

            # Convert string "YYYY-MM-DD"
            visit_date = datetime.strptime(item["date"], "%Y-%m-%d").date()

            ticket = Ticket(
                t_id,
                name=item["ticketType"],
                quantity=item["quantity"],
                unitPrice=item["unitPrice"],
                visitDate=visit_date,
                visitTime=item.get("time"),
                parkName=item["park"],
                ticketName=item["ticketType"],
                quotaAvailable=999
            )

            order.addItem(ticket)
            system.ticketList.append(ticket)

        # ---------------------
        # MERCHANDISE ITEM
        # ---------------------
        elif item["category"].lower() == "merch":

            # Generate proper merch ID
            m_id = f"M{len(system.merchList)+1:03d}"

            merch = Merchandise(
                itemID=m_id,
                name=item["label"],
                quantity=item["quantity"],
                unitPrice=item["unitPrice"],
                category="Merch",
                stock=999
            )

            order.addItem(merch)
            system.merchList.append(merch)

    # Save order
    system.orderList.append(order)

    # Payment
    total = order.calculateTotal()
    pay_id = system._next_payment_id()
    payment = Payment(pay_id, orderID, total, "success")
    payment.processPayment()
    system.paymentList.append(payment)

    # Receipt
    rec_id = system._next_receipt_id()
    receipt = Receipt(rec_id, orderID, pay_id)
    system.receiptList.append(receipt)

    # Save to JSON
    system.saveData()

    return jsonify({"success": True, "orderID": orderID, "total": total})

# ============================================
# OTHER ROUTES 
# ============================================
@app.route("/orders")
def orders():
    return render_template("orders.html")

# ============================================
# SUBMIT REVIEW 
# ============================================
@app.route("/api/submit_review", methods=["POST"])
def api_submit_review():

    if "userID" not in session:
        return jsonify({"error": "not logged in"}), 401

    # -----------------------------------------
    # read normal text fields
    # -----------------------------------------
    rating = int(request.form.get("rating", 0))
    comment = request.form.get("comment", "")
    userID = session["userID"]

    # -----------------------------------------
    # Save uploaded images
    # -----------------------------------------
    photos = []
    photo_files = request.files.getlist("photos")

    os.makedirs("static/review_photos", exist_ok=True)

    for idx, file in enumerate(photo_files[:3]):   # limit to 3
        ext = file.filename.rsplit(".", 1)[-1]
        filename = f"review_{userID}_{datetime.now().timestamp()}_{idx}.{ext}"
        file_path = os.path.join("static/review_photos", filename)

        file.save(file_path)
        photos.append(filename)

    # -----------------------------------------
    # Build review entry
    # -----------------------------------------
    review_entry = {
        "reviewID": f"RV{datetime.now().timestamp()}",
        "userID": userID,
        "rating": rating,
        "comment": comment,
        "photos": photos,
        "date": date.today().isoformat()
    }

    # -----------------------------------------
    # Append to JSON
    # -----------------------------------------
    review_path = os.path.join("data", "reviews.json")
    if not os.path.exists(review_path):
        with open(review_path, "w") as f:
            json.dump([], f)

    with open(review_path, "r") as f:
        reviews = json.load(f)

    reviews.append(review_entry)

    with open(review_path, "w") as f:
        json.dump(reviews, f, indent=4)

    return jsonify({"success": True})

# -----------------------------------------
# LOAD REAL REVIEW
# -----------------------------------------
@app.route("/api/reviews")
def api_reviews():
    review_path = os.path.join("data", "reviews.json")
    if not os.path.exists(review_path):
        return jsonify([])

    with open(review_path, "r") as f:
        reviews = json.load(f)

    return jsonify(reviews)

# -----------------------------------------
# CANCEL ORDER  
# -----------------------------------------
@app.route("/api/cancel_order", methods=["POST"])
def api_cancel_order():
    data = request.json
    orderID = data.get("orderID")

    # Update the in-memory list used by /api/orders
    updated = False
    for o in system.orderList:
        if o.orderID == orderID:
            o.status = "cancel_pending"
            updated = True
            break

    if not updated:
        return jsonify({"error": "Order not found"}), 404

    # Save to the correct file (orders.json)
    system.saveData()

    return jsonify({"success": True})

if __name__ == "__main__":
    app.run(debug=True)
