# tests/complex_in.py

def greet(name="World"):
    msg = f"Hello, {name}"
    print(msg)
    return msg


def factorial(n):
    if n <= 1:
        return 1
    return n * factorial(n - 1)


def data_ops():
    arr = [1, 2, 3]
    arr.append(4)
    arr.pop()
    arr.pop(0)
    arr.insert(1, 99)
    if 99 in arr:
        print("99 is there")
    if 42 not in arr:
        print("42 is missing")

    d = {"a": 1, "b": 2}
    print(list(d.keys()))
    print(list(d.values()))
    print(list(d.items()))

    s = set()
    s.add(5)
    s.add(10)
    s.discard(5)
    return arr, d, s


def loop_test():
    for i in range(5):
        if i == 2:
            continue
        if i == 3:
            break
        print(i)

    x = 0
    while x < 5:
        if x == 4:
            pass
        print(x)
        x += 1


class BankAccount:
    interest_rate = 0.05

    def __init__(self, owner, balance):
        self.owner = owner
        self.balance = balance

    def deposit(self, amount):
        self.balance += amount
        print(f"Deposited {amount}, new balance = {self.balance}")

    def withdraw(self, amount):
        if amount > self.balance:
            print("Insufficient funds")
        else:
            self.balance -= amount
            print(f"Withdrew {amount}, new balance = {self.balance}")


def search_demo(arr, target):
    lo, hi = 0, len(arr) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if arr[mid] == target:
            return mid
        elif arr[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1


def ask_name():
    name = input("Enter your name: ")
    print("Hi", name)
