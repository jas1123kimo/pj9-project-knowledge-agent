"""Host-side capacity model for the synthetic SIM-A firmware."""

MAX_READ_ATTEMPTS = 4
MAX_DMA_BYTES = 4096
MAX_QUEUE_ENTRIES = 32

LIMITS = {
    "read_attempts": MAX_READ_ATTEMPTS,
    "dma_transfer": MAX_DMA_BYTES,
    "queue_depth": MAX_QUEUE_ENTRIES,
}


def accepts(feature, size):
    return feature in LIMITS and 0 < size <= LIMITS[feature]
