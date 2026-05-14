#ifndef CMX_RUNTIME_H
#define CMX_RUNTIME_H

#include <stdlib.h>
#include <stdio.h>
#include <string.h>

/* Simple dynamic integer-array type used by generated C */
typedef struct {
    int *data;
    size_t length;
    size_t capacity;
} cmx_array_t;

/* array helpers */
cmx_array_t *cmx_array_new(void);
cmx_array_t *cmx_array_from_ints(const int *vals, size_t n);
int cmx_array_get(cmx_array_t *a, size_t idx);
void cmx_array_push(cmx_array_t *a, int v);
int cmx_array_pop(cmx_array_t *a);
void cmx_array_shift(cmx_array_t *a);
void cmx_array_splice(cmx_array_t *a, size_t idx, size_t del, int v);
int cmx_array_indexof(cmx_array_t *a, int v);
int cmx_array_includes(cmx_array_t *a, int v);

/* set/map stubs (simple placeholders) */
typedef struct { void *impl; } cmx_set_t;
cmx_set_t *cmx_set_new(void);
void cmx_set_add(cmx_set_t *s, int v);
void cmx_set_delete(cmx_set_t *s, int v);

/* map helpers (stub - returns an int array placeholder) */
cmx_array_t *cmx_map_keys(void *map);
cmx_array_t *cmx_map_values(void *map);
cmx_array_t *cmx_map_entries(void *map);

/* simple input helper */
char *cmx_input(const char *prompt);

#endif /* CMX_RUNTIME_H */
