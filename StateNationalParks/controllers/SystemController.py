import json
import os
from datetime import date, datetime

from models.Order import Order
from models.Ticket import Ticket
from models.Merchandise import Merchandise   # will use later
from models.Payment import Payment
from models.Receipt import Receipt


class SystemController:
    """
    Coordinates core operations: orders, tickets, merchandise, payments, receipts.
    """

    def __init__(self, data_dir="data"):
        self.data_dir = data_dir

        self.orderList = []     # List[Order]
        self.ticketList = []    # List[Ticket]
        self.merchList = []     # List[Merchandise]
        self.paymentList = []   # List[Payment]
        self.receiptList = []   # List[Receipt]

        self.loadData()

    # -------------------------------------------------
    # Helper: file path + safe JSON read/write
    # -------------------------------------------------
    def _path(self, filename: str) -> str:
        return os.path.join(self.data_dir, filename)

    def _load_json(self, filename, default):
        path = self._path(filename)
        try:
            with open(path, "r") as f:
                data = json.load(f)
            # if file had `{}` instead of `[]`, normalise
            if isinstance(data, dict):
                return default
            return data
        except (FileNotFoundError, json.JSONDecodeError):
            return default

    def _save_json(self, filename, data):
        path = self._path(filename)
        with open(path, "w") as f:
            json.dump(data, f, indent=4, default=str)

    # -------------------------------------------------
    # Load / Save all data
    # -------------------------------------------------
    def loadData(self):
        """Rebuilds objects from JSON files (orders, payments, receipts)."""

        self.orderList = []
        self.ticketList = []
        self.paymentList = []
        self.receiptList = []

        # ---- Orders (with embedded items) ----
        raw_orders = self._load_json("orders.json", [])

        for o in raw_orders:
            order = Order(
                o["orderID"],
                o["customerID"],
                datetime.fromisoformat(o["orderDate"]),
                o.get("status", "pending"),
            )

            for it in o.get("items", []):
                if it.get("type") == "ticket":
                    t = Ticket(
                        it["itemID"],
                        it["name"],
                        it["quantity"],
                        float(it["unitPrice"]),
                        date.fromisoformat(it["visitDate"]),
                        it.get("visitTime"),                   
                        it["parkName"],
                        it["ticketName"],
                        it.get("quotaAvailable", 0),
                    )
                    t.entryTime = it.get("entryTime")   
                    order.addItem(t)
                    self.ticketList.append(t)

                elif it.get("type") == "merch":
                    m = Merchandise(
                        it["itemID"],
                        it["name"],
                        it["quantity"],
                        float(it["unitPrice"]),
                        it.get("category", "Merch"),
                        it.get("stock", 999)
                    )

                    order.addItem(m)
                    self.orderList.append(order)

        # ---- Payments ----
        raw_payments = self._load_json("payments.json", [])
        for p in raw_payments:
            pay = Payment(
                p["paymentID"],
                p["orderID"],
                float(p["amount"]),
                p.get("status", "success"),
            )
            self.paymentList.append(pay)

        # ---- Receipts ----
        raw_receipts = self._load_json("receipts.json", [])
        for r in raw_receipts:
            rec = Receipt(
                r["receiptID"],
                r["orderID"],
                r["paymentID"],
            )
            # override dateIssued if present
            if "dateIssued" in r:
                rec.dateIssued = date.fromisoformat(r["dateIssued"])
            self.receiptList.append(rec)

    def saveData(self):
        """Serialises orders, payments, receipts back to JSON."""

        orders_json = []
        for o in self.orderList:
            order_dict = {
                "orderID": o.orderID,
                "customerID": o.customerID,
                "orderDate": (o.orderDate.isoformat()
                              if hasattr(o.orderDate, "isoformat") 
                                else o.orderDate),
                "status": o.status,
                "totalSubtotal": o.calculateTotal(),

                "items": [],
                
            }
            for it in o.items:
                if isinstance(it, Ticket):
                    order_dict["items"].append(
                        {
                            "type": "ticket",
                            "itemID": it.itemID,
                            "name": it.parkName,
                            "quantity": it.quantity,
                            "unitPrice": it.unitPrice,
                            "visitDate": it.visitDate.isoformat(),
                            "visitTime": it.visitTime,  
                            "parkName": it.parkName,
                            "ticketName": it.ticketName,
                            "entryTime": getattr(it, "entryTime", None),    
                            "subtotal": it.calculateSubtotal()

                        }
                    )
                elif isinstance(it, Merchandise):
                    order_dict["items"].append({
                        "type": "merch",
                        "itemID": it.itemID,
                        "name": it.name,
                        "quantity": it.quantity,
                        "unitPrice": it.unitPrice,
                        "category": it.category,
                        "subtotal": it.calculateSubtotal()

                    })

            orders_json.append(order_dict)

        payments_json = [
            {
                "paymentID": p.paymentID,
                "orderID": p.orderID,
                "amount": p.amount,
                "status": p.status,
            }
            for p in self.paymentList
        ]

        receipts_json = [
            {
                "receiptID": r.receiptID,
                "orderID": r.orderID,
                "paymentID": r.paymentID,
                "dateIssued": r.dateIssued.isoformat(),
            }
            for r in self.receiptList
        ]

        self._save_json("orders.json", orders_json)
        self._save_json("payments.json", payments_json)
        self._save_json("receipts.json", receipts_json)

    # -------------------------------------------------
    # ID helpers
    # -------------------------------------------------
    def _next_order_id(self) -> str:
        return f"O{len(self.orderList) + 1:03d}"

    def _next_ticket_id(self) -> str:
        return f"T{len(self.ticketList) + 1:03d}"

    def _next_payment_id(self) -> str:
        return f"P{len(self.paymentList) + 1:03d}"

    def _next_receipt_id(self) -> str:
        return f"R{len(self.receiptList) + 1:03d}"

    # -------------------------------------------------
    # Ticket purchase
    # -------------------------------------------------
    def purchaseTicket(self, customer, ticketFormData: dict) -> Order:
        """
        Creates a new Order with one or two Ticket items (adult/child),
        processes a Payment and generates a Receipt.

        ticketFormData keys (from homepage form):
          - parkName: str
          - visitDate: datetime.date
          - adults: int
          - kids: int
        """
        visit_time = ticketFormData.get("visitTime")

        park_name = ticketFormData["parkName"]
        visit_date = ticketFormData["visitDate"]
        adults = int(ticketFormData.get("adults", 0))
        kids = int(ticketFormData.get("kids", 0))

        # if nothing selected, do nothing
        if adults <= 0 and kids <= 0:
            raise ValueError("At least one ticket must be selected.")

        # --- create Order ---
        orderID = self._next_order_id()
        order = Order(
            orderID=orderID,
            customerID=customer.userID,
            orderDate=date.today(),
            status="completed",
        )

        ADULT_PRICE = 45.0
        CHILD_PRICE = 25.0
        QUOTA_DEFAULT = 999

        # adult ticket item
        if adults > 0:
            t_id = self._next_ticket_id()
            ticket = Ticket(
                t_id,
                name="Adult",
                quantity=adults,
                unitPrice=ADULT_PRICE,
                visitDate=visit_date,
                visitTime=visit_time,
                parkName=park_name,
                ticketName="Adult",
                quotaAvailable=QUOTA_DEFAULT,
            )
            ticket.entryTime = ticketFormData.get("visitTime")   
            order.addItem(ticket)
            self.ticketList.append(ticket)

        # child ticket item
        if kids > 0:
            t_id = self._next_ticket_id()
            ticket = Ticket(
                t_id,
                name="Child",
                quantity=kids,
                unitPrice=CHILD_PRICE,
                visitDate=visit_date,
                visitTime=visit_time,
                parkName=park_name,
                ticketName="Child",
                quotaAvailable=QUOTA_DEFAULT,
            )
            ticket.entryTime = ticketFormData.get("visitTime")   
            order.addItem(ticket)
            self.ticketList.append(ticket)

        # add order to list
        self.orderList.append(order)

        # --- Payment + Receipt ---
        total_amount = order.calculateTotal()
        pay_id = self._next_payment_id()
        payment = Payment(pay_id, orderID, total_amount, status="success")
        payment.processPayment()
        self.paymentList.append(payment)

        receipt_id = self._next_receipt_id()
        receipt = Receipt(receipt_id, orderID, pay_id)
        self.receiptList.append(receipt)

        # persist to JSON
        self.saveData()

        return order
    
    # -------------------------------------------------
    # Merchandise purchase
    # -------------------------------------------------
    def purchaseMerch(self, customer, merchData: dict) -> Order:
        """
        Creates an order for merchandise only.
        merchData keys:
            - name
            - price
            - qty
            - category
            - stock
        """

        name = merchData["name"]
        price = float(merchData["price"])
        qty = int(merchData["qty"])
        category = merchData["category"]
        stock = merchData["stock"]

        # ----- create Order -----
        orderID = self._next_order_id()
        order = Order(
            orderID=orderID,
            customerID=customer.userID,
            orderDate=date.today(),
            status="completed",
        )

        # ---- create merchandise item ----
        m_id = f"M{len(self.merchList)+1:03d}"
        merch_item = Merchandise(
            itemID=m_id,
            name=name,
            quantity=qty,
            unitPrice=price,
            category=category,
            stock=stock
        )

        order.addItem(merch_item)
        self.merchList.append(merch_item)

        # ---- Payment + Receipt ----
        total_amount = order.calculateTotal()
        pay_id = self._next_payment_id()
        payment = Payment(pay_id, orderID, total_amount, status="success")
        payment.processPayment()
        self.paymentList.append(payment)

        receipt_id = self._next_receipt_id()
        receipt = Receipt(receipt_id, orderID, pay_id)
        self.receiptList.append(receipt)

        # save JSON
        self.orderList.append(order)
        self.saveData()

        return order

    # -------------------------------------------------
    # ORDERS COMBINE (ticket + merch)
    # -------------------------------------------------
    def createCombinedOrder(self, customer, tickets, merchItems):
        orderID = self._next_order_id()
        order = Order(orderID, customer.userID, date.today(), "completed")

        # ADD TICKETS
        for t in tickets:
            item = Ticket(
                self._next_ticket_id(),
                name=t["ticketType"],
                quantity=t["quantity"],
                unitPrice=t["unitPrice"],
                visitDate=date.fromisoformat(t["visitDate"]),
                visitTime=t["visitTime"],
                parkName=t["parkName"],
                ticketName=t["ticketType"],
                quotaAvailable=999,
            )
            order.addItem(item)
            self.ticketList.append(item)

        # ADD MERCH
        for m in merchItems:
            item = Merchandise(
                itemID=f"M{len(self.merchList)+1:03d}",
                name=m["label"],
                quantity=m["quantity"],
                unitPrice=m["unitPrice"],
                category="Merch",
                stock=999
            )
            order.addItem(item)
            self.merchList.append(item)

        # PAYMENT
        amount = order.calculateTotal()
        payID = self._next_payment_id()
        payment = Payment(payID, orderID, amount, "success")
        payment.processPayment()
        self.paymentList.append(payment)

        # RECEIPT
        recID = self._next_receipt_id()
        receipt = Receipt(recID, orderID, payID)
        self.receiptList.append(receipt)

        self.orderList.append(order)
        self.saveData()
        return order


