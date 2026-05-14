#include "cmx_runtime.h"

/* ----------------- array impl ----------------- */
static void _ensure_capacity(cmx_array_t *a, size_t mincap) {
    if (a->capacity >= mincap) return;
    size_t newcap = a->capacity ? a->capacity * 2 : 4;
    while (newcap < mincap) newcap *= 2;
    a->data = (int*)realloc(a->data, sizeof(int) * newcap);
    a->capacity = newcap;
}

cmx_array_t *cmx_array_new(void) {
    cmx_array_t *a = (cmx_array_t*)malloc(sizeof(cmx_array_t));
    a->data = NULL;
    a->length = 0;
    a->capacity = 0;
    return a;
}

cmx_array_t *cmx_array_from_ints(const int *vals, size_t n) {
    cmx_array_t *a = cmx_array_new();
    if (n == 0) return a;
    a->data = (int*)malloc(sizeof(int)*n);
    memcpy(a->data, vals, sizeof(int)*n);
    a->length = n;
    a->capacity = n;
    return a;
}

int cmx_array_get(cmx_array_t *a, size_t idx) {
    if (!a || idx >= a->length) return 0;
    return a->data[idx];
}

void cmx_array_push(cmx_array_t *a, int v) {
    if (!a) return;
    _ensure_capacity(a, a->length + 1);
    a->data[a->length++] = v;
}

int cmx_array_pop(cmx_array_t *a) {
    if (!a || a->length == 0) return 0;
    return a->data[--a->length];
}

void cmx_array_shift(cmx_array_t *a) {
    if (!a || a->length == 0) return;
    memmove(a->data, a->data + 1, (a->length - 1) * sizeof(int));
    a->length--;
}

void cmx_array_splice(cmx_array_t *a, size_t idx, size_t del, int v) {
    if (!a) return;
    if (idx > a->length) idx = a->length;
    if (del > a->length - idx) del = a->length - idx;
    /* remove 'del' elements */
    if (del > 0) {
        memmove(a->data + idx, a->data + idx + del, (a->length - idx - del) * sizeof(int));
        a->length -= del;
    }
    /* insert single value v at idx if v is provided (we assume v != 0 as heuristic) */
    if (v || del == 0) {
        _ensure_capacity(a, a->length + 1);
        memmove(a->data + idx + 1, a->data + idx, (a->length - idx) * sizeof(int));
        a->data[idx] = v;
        a->length++;
    }
}

int cmx_array_indexof(cmx_array_t *a, int v) {
    if (!a) return -1;
    for (size_t i = 0; i < a->length; ++i) if (a->data[i] == v) return (int)i;
    return -1;
}

int cmx_array_includes(cmx_array_t *a, int v) {
    return cmx_array_indexof(a, v) >= 0;
}

/* ----------------- set/map stubs ----------------- */
cmx_set_t *cmx_set_new(void) {
    return (cmx_set_t*)calloc(1, sizeof(cmx_set_t));
}
void cmx_set_add(cmx_set_t *s, int v) { (void)s; (void)v; /* no-op stub */ }
void cmx_set_delete(cmx_set_t *s, int v) { (void)s; (void)v; /* no-op stub */ }

cmx_array_t *cmx_map_keys(void *map) { (void)map; return cmx_array_new(); }
cmx_array_t *cmx_map_values(void *map) { (void)map; return cmx_array_new(); }
cmx_array_t *cmx_map_entries(void *map) { (void)map; return cmx_array_new(); }

/* ----------------- input ----------------- */
char *cmx_input(const char *prompt) {
    static char buf[1024];
    if (prompt) printf("%s", prompt);
    if (!fgets(buf, sizeof(buf), stdin)) return NULL;
    /* trim newline */
    size_t len = strlen(buf);
    if (len && buf[len-1] == '\n') buf[len-1] = '\0';
    return buf;
}

