CASES = [
    {
        "id": "url_shortener",
        "query": "Design a URL shortener like Bitly",
        "answers": {
            "How many users do you expect?": "100 million monthly users, 10 million daily users",
            "How much traffic?": "10 billion redirects per month, very read-heavy",
            "What is out of scope?": "Custom domains and billing",
        },
        "media": False,
        "dau": 10_000_000,
        "avg_rps": (3_000, 5_000),  # 10B / 30 days / 86,400 s = about 3,858
        "must_have": [
            "An endpoint that creates a short URL",
            "An endpoint that redirects a short URL to the original URL",
            "The short URL to long URL mapping is cached",
            "Clicks are recorded in the background, not during the redirect",
        ],
    },
    {
        "id": "instagram",
        "query": "Design Instagram",
        "answers": {
            "How many users do you expect?": "1 billion monthly users, 500 million daily users",
            "Which features are in scope?": "Photo posts, follows, likes, comments and a home feed",
            "Is eventual consistency acceptable?": "Yes for feeds and like counts",
        },
        "media": True,
        "dau": 500_000_000,
        "avg_rps": (30_000, 600_000),  # about 5 to 100 requests per user per day
        "must_have": [
            "Tables for users, posts and follows",
            "An endpoint that returns the home feed",
            "Photos are kept in object storage and served through a CDN",
            "Feed updates or notifications run as background jobs",
        ],
    },
]
