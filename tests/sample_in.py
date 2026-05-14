# sample_test.py

def greet(name="World"):
    msg = f"Hello, {name}"
    print(msg)
    return msg


def factorial(n):
    if n <= 1:
        return 1
    return n * factorial(n - 1)


def fibonacci(n):
    seq = [0, 1]
    while len(seq) < n:
        seq.append(seq[-1] + seq[-2])
    return seq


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

    def apply_interest(self):
        self.balance += self.balance * BankAccount.interest_rate


def ds_operations():
    arr = [1, 2, 3]
    arr.append(4)
    arr.pop()
    arr.pop(0)
    arr.insert(1, 99)
    arr.remove(2)

    d = {"a": 1, "b": 2}
    print(list(d.keys()))
    print(list(d.values()))
    print(list(d.items()))

    if "a" in d:
        print("dict has key a")
    if 99 in arr:
        print("99 found in arr")
    if 50 not in arr:
        print("50 not found")

    tup = (10, 20)
    x, y = tup
    return x + y


def set_ops():
    s = set()
    s.add(5)
    s.add(10)
    s.remove(5)
    return s


def squares(arr):
    return [x * x for x in arr]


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


def quicksort(arr):
    if len(arr) <= 1:
        return arr
    pivot = arr[len(arr) // 2]
    left = [x for x in arr if x < pivot]
    mid = [x for x in arr if x == pivot]
    right = [x for x in arr if x > pivot]
    return quicksort(left) + mid + quicksort(right)


def ask_name():
    name = input("Enter your name: ")
    print("Hi", name)


if __name__ == "__main__":
    print("Factorial 5:", factorial(5))
    print("Fibonacci 7:", fibonacci(7))
    ds_operations()
    set_ops()
    print("Squares:", squares([1, 2, 3, 4]))
    loop_test()
    print("Binary Search:", search_demo([1, 3, 5, 7, 9], 7))
    print("QuickSort:", quicksort([3, 6, 1, 5, 9, 2]))
