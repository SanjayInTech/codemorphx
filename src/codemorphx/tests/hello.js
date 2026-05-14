function factorial(n) {
  if (n <= 1) return 1;
  return n * factorial(n - 1);
}

let arr = [1, 2, 3];
arr.push(4);
console.log("Array length:", arr.length);

for (let i = 0; i < arr.length; i++) {
  console.log("Value:", arr[i], "Fact:", factorial(arr[i]));
}
