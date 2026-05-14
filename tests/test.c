#include <stdio.h>
#include <stdlib.h>

// Define a stack node
struct Node {
    int data;
    struct Node* next;
};

// Push operation
void push(struct Node** top, int value) {
    struct Node* newNode = (struct Node*)malloc(sizeof(struct Node));
    newNode->data = value;
    newNode->next = *top;
    *top = newNode;
}

// Pop operation
int pop(struct Node** top) {
    if (*top == NULL) {
        printf("Stack Underflow\n");
        return -1;
    }
    struct Node* temp = *top;
    int val = temp->data;
    *top = temp->next;
    free(temp);
    return val;
}

// Recursive factorial
int factorial(int n) {
    if (n <= 1) return 1;
    return n * factorial(n - 1);
}

// Pointer demo
void pointer_demo() {
    int x = 10;
    int* p = &x;
    *p = 20;
    printf("Pointer demo: x = %d\n", x);

    int arr[3] = {0, 0, 0};
    int* q = arr;
    *(q + 1) = 42;
    printf("Pointer demo: arr[1] = %d\n", arr[1]);
}

int main() {
    printf("=== Pointer Demo ===\n");
    pointer_demo();

    printf("=== Factorial ===\n");
    printf("fact(5) = %d\n", factorial(5));

    printf("=== Stack ===\n");
    struct Node* top = NULL;
    push(&top, 10);
    push(&top, 20);
    push(&top, 30);
    printf("Popped: %d\n", pop(&top));
    printf("Popped: %d\n", pop(&top));
    printf("Popped: %d\n", pop(&top));
    printf("Popped: %d\n", pop(&top));
    return 0;
}
