#ifndef MCM_SNAPSHOT_H
#define MCM_SNAPSHOT_H
#include "market_store.h"
#define SNAPSHOT_HEADER_SIZE 48u
#define SNAPSHOT_MAX_SIZE (48u + 336u*MCM_MAX_ITEMS + 24u*MCM_MAX_OFFERS + 28u*MCM_MAX_TRADES + MCM_EXTENSION_MAX)
/* Owned allocation returned only on success; failures leave all outputs intact.
 * errno is EINVAL for malformed state/wire, otherwise the underlying I/O error.
 * Inputs and outputs must be non-NULL and disjoint. */
int snapshot_encode(const market_store *store, uint8_t **wire, size_t *size);
int snapshot_decode(const uint8_t *wire, size_t size, market_store *store);
/* ENOENT alone publishes an empty store. Runtime context is preserved. */
int snapshot_load(const char *path, market_store *store);
int snapshot_save(const char *path, const market_store *store);
#ifdef MCM_TEST_PERSISTENCE
void snapshot_test_fault(const char *point);
#endif
#endif
