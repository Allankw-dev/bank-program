import getpass
import json
import os
import sys
import time
from decimal import Decimal, InvalidOperation
from datetime import datetime

from bank_pin import hash_pin, is_valid_pin_format, needs_rehash, verify_pin

MAX_ATTEMPTS = 3
LOCK_SECONDS = 5 * 60


def _now():
    return time.time()


class BankAccount:
    def __init__(self, filename="account.json"):
        self.filename = filename
        self.balance = Decimal('0.00')
        self.transactions = []
        self.pin = None  # a salted hash (older accounts may still hold a plain-text PIN)
        self.failed_attempts = 0
        self.locked_until = 0.0
        self.load_data()

    def load_data(self):
        """Load account data from file if it exists"""
        if os.path.exists(self.filename):
            try:
                with open(self.filename, 'r') as f:
                    data = json.load(f)
                    self.balance = Decimal(str(data.get('balance', '0.00')))
                    self.transactions = data.get('transactions', [])
                    self.pin = data.get('pin')
                    self.failed_attempts = int(data.get('failed_attempts', 0))
                    self.locked_until = float(data.get('locked_until', 0.0))
            except Exception as e:
                # Keep the unreadable file instead of silently destroying the account.
                backup = f"{self.filename}.corrupt"
                try:
                    os.replace(self.filename, backup)
                    print(f"⚠️ Error loading data ({e}). The old file was kept as {backup}; starting a new account.")
                except OSError:
                    print(f"⚠️ Error loading data, resetting account: {e}")
                self.balance = Decimal('0.00')
                self.transactions = []
                self.pin = None
                self.failed_attempts = 0
                self.locked_until = 0.0
                self.save_data()

    def save_data(self):
        """Save account data to file (written atomically, readable only by the owner)"""
        try:
            data = {
                'balance': str(self.balance),
                'transactions': self.transactions,
                'pin': self.pin,
                'failed_attempts': self.failed_attempts,
                'locked_until': self.locked_until
            }
            tmp_name = f"{self.filename}.tmp"
            fd = os.open(tmp_name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w') as f:
                json.dump(data, f, indent=2)
            try:
                os.chmod(tmp_name, 0o600)
            except OSError:
                pass  # not supported on every platform
            os.replace(tmp_name, self.filename)
        except Exception as e:
            print(f"⚠️ Error saving data: {e}")

    def authenticate(self):
        """Require user to set or enter a PIN. The PIN is hidden while typing and never stored in plain text."""
        if self.pin is None:
            while True:
                print("💳 No PIN set. Please create a 4-digit PIN.")
                new_pin = getpass.getpass("Enter new PIN: ")
                confirm_pin = getpass.getpass("Confirm PIN: ")
                if new_pin == confirm_pin and is_valid_pin_format(new_pin):
                    self.pin = hash_pin(new_pin)
                    self.save_data()
                    print("✅ PIN set successfully!\n")
                    return True
                print("❌ PINs do not match or invalid. Try again.")

        remaining = int(self.locked_until - _now())
        if remaining > 0:
            minutes, seconds = divmod(remaining, 60)
            print(f"🔒 Account locked after too many wrong attempts. Try again in {minutes}m {seconds}s.")
            sys.exit(1)

        while True:
            entered = getpass.getpass("Enter your PIN: ")
            if verify_pin(entered, self.pin):
                if needs_rehash(self.pin):
                    self.pin = hash_pin(entered)  # upgrades legacy plain-text PINs
                self.failed_attempts = 0
                self.locked_until = 0.0
                self.save_data()
                print("✅ PIN verified. Welcome!\n")
                return True

            self.failed_attempts += 1
            if self.failed_attempts >= MAX_ATTEMPTS:
                self.failed_attempts = 0
                self.locked_until = _now() + LOCK_SECONDS
                self.save_data()
                print(f"🚫 Too many wrong attempts. Account locked for {LOCK_SECONDS // 60} minutes.")
                sys.exit(1)
            self.save_data()
            print(f"❌ Incorrect PIN. {MAX_ATTEMPTS - self.failed_attempts} attempt(s) left.")

    def sanitize_input(self, amount_str):
        """Clean user input to remove $ or commas"""
        try:
            clean = amount_str.replace('$', '').replace(',', '').strip()
            return Decimal(clean)
        except (InvalidOperation, AttributeError):
            return None

    def show_balance(self):
        print(f"\n{'='*40}")
        print(f"💰 Your current balance: ${self.balance:.2f}")
        print(f"{'='*40}")

    def deposit(self):
        amount_str = input("Enter amount to deposit: $")
        amount = self.sanitize_input(amount_str)
        if amount is None or amount <= 0:
            print("❌ Invalid amount! Must be a positive number.")
            return

        self.balance += amount
        transaction = {
            'type': 'DEPOSIT',
            'amount': float(amount),
            'timestamp': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            'balance_after': float(self.balance)
        }
        self.transactions.append(transaction)
        self.save_data()
        print(f"✓ Deposit successful! New balance: ${self.balance:.2f}")

    def withdraw(self):
        amount_str = input("Enter amount to withdraw: $")
        amount = self.sanitize_input(amount_str)
        if amount is None or amount <= 0:
            print("❌ Invalid amount! Must be a positive number.")
            return

        if amount > self.balance:
            print(f"❌ Insufficient balance! Available: ${self.balance:.2f}")
            return

        self.balance -= amount
        transaction = {
            'type': 'WITHDRAWAL',
            'amount': float(amount),
            'timestamp': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            'balance_after': float(self.balance)
        }
        self.transactions.append(transaction)
        self.save_data()
        print(f"✓ Withdrawal successful! New balance: ${self.balance:.2f}")

    def show_history(self):
        if not self.transactions:
            print("\n❌ No transactions yet!")
            return

        print(f"\n{'='*70}")
        print(
            f"{'Transaction Type':<15} {'Amount':<12} {'Balance':<12} {'Date & Time':<25}")
        print(f"{'='*70}")

        for txn in self.transactions:
            print(
                f"{txn['type']:<15} ${txn['amount']:<11.2f} ${txn['balance_after']:<11.2f} {txn['timestamp']:<25}")

        print(f"{'='*70}")

    def run(self):
        print("\n" + "="*40)
        print("   🏦 Welcome to Bank Account Program")
        print("="*40)

        self.authenticate()

        while True:
            print("\n1. Show balance")
            print("2. Deposit")
            print("3. Withdraw")
            print("4. Transaction History")
            print("5. Exit")

            choice = input("\nEnter your choice (1-5): ").strip()

            if choice == "1":
                self.show_balance()
            elif choice == "2":
                self.deposit()
            elif choice == "3":
                self.withdraw()
            elif choice == "4":
                self.show_history()
            elif choice == "5":
                print("\n✓ Thank you for using Bank Program. Goodbye!")
                break
            else:
                print("❌ Invalid choice! Please enter 1-5.")


if __name__ == "__main__":
    account = BankAccount()
    account.run()
