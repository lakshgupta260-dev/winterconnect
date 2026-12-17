"""Constants and status labels for WinterConnect requests."""

ALLOWED_CATEGORIES = {"BLANKETS", "WARM_CLOTHES", "FOOD", "TEMPORARY_SHELTER", "OTHER"}
ALLOWED_URGENCIES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
ALLOWED_SOURCES = {"WEBSITE", "NGO_ASSISTED", "VOLUNTEER_ASSISTED"}

PRIORITY_RANK = {
    "CRITICAL": "1",
    "HIGH": "2",
    "MEDIUM": "3",
    "LOW": "4",
}

ALLOWED_IMAGE_CONTENT_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}

PUBLIC_STATUS_LABELS = {
    "RECEIVED": "Request received",
    "UNDER_REVIEW": "Under NGO review",
    "INFO_REQUESTED": "Additional information requested",
    "APPROVED": "Approved by NGO",
    "PARTIALLY_ALLOCATED": "Partially fulfilled — resources allocated",
    "ALLOCATED": "Resources allocated",
    "DELIVERY_IN_PROGRESS": "Delivery in progress",
    "DELIVERED": "Delivered",
    "PARTIALLY_FULFILLED": "Partially fulfilled",
    "REJECTED": "Request could not be fulfilled",
    "CANCELLED": "Request cancelled",
}
