"""Host-side capacity model for the synthetic SIM-B firmware."""

MAX_DMA_BYTES = 16384
MAX_JOURNAL_COPIES = 2

LIMITS = {
    "dma_transfer": MAX_DMA_BYTES,
    "journal_copies": MAX_JOURNAL_COPIES,
}


def accepts(feature, size):
    return feature in LIMITS and 0 < size <= LIMITS[feature]
