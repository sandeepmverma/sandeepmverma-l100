"""Curated deterministic travel catalog for beach, mountain, and city holidays.

Provides reliable, zero-flake destination, weather, flight, and hotel data for local demos,
evaluations, and CI while keeping the tool layer cleanly decoupled for optional live APIs.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WeatherProfile:
    avg_high_c: float
    avg_low_c: float
    condition_summary: str
    rain_probability_pct: int
    weather_advisory: str
    packing_tips: tuple[str, ...]


@dataclass(frozen=True)
class FlightRecord:
    flight_id: str
    airline: str
    stops: int
    duration_hours: float
    round_trip_price_usd: float
    cabin_class: str


@dataclass(frozen=True)
class HotelRecord:
    hotel_id: str
    hotel_name: str
    star_rating: float
    neighborhood: str
    nightly_rate_usd: float
    amenities: tuple[str, ...]


@dataclass(frozen=True)
class DestinationRecord:
    name: str
    country: str
    category: str  # "beach" | "mountain" | "city"
    highlights: tuple[str, ...]
    best_months: tuple[str, ...]
    daily_activity_usd: float
    weather_by_season: dict[str, WeatherProfile]
    flights: tuple[FlightRecord, ...]
    hotels: tuple[HotelRecord, ...]


MONTH_TO_SEASON: dict[str, str] = {
    "december": "winter",
    "january": "winter",
    "february": "winter",
    "march": "spring",
    "april": "spring",
    "may": "spring",
    "june": "summer",
    "july": "summer",
    "august": "summer",
    "september": "autumn",
    "october": "autumn",
    "november": "autumn",
}


TRAVEL_CATALOG: dict[str, DestinationRecord] = {
    # =========================================================================
    # BEACH DESTINATIONS (Budget -> Mid-range -> Premium)
    # =========================================================================
    "cancun": DestinationRecord(
        name="Cancun",
        country="Mexico",
        category="beach",
        highlights=(
            "Playa Delfines turquoise shoreline",
            "Isla Mujeres catamaran & snorkeling day trip",
            "Chichen Itza & sacred cenote swim",
        ),
        best_months=("December", "January", "February", "March", "April"),
        daily_activity_usd=65.0,
        weather_by_season={
            "winter": WeatherProfile(
                28.0, 20.0, "Warm, sunny, and dry", 15,
                "Ideal beach weather with calm Caribbean water.",
                ("Reef-safe sunscreen", "Swimwear", "Light linen shirt"),
            ),
            "spring": WeatherProfile(
                30.0, 22.0, "Bright sunshine with light sea breeze", 20,
                "Great swimming and snorkeling visibility.",
                ("UV sunglasses", "Snorkel mask", "Breathable sandals"),
            ),
            "summer": WeatherProfile(
                33.0, 25.0, "Hot and humid with brief afternoon showers", 45,
                "Schedule outdoor tours in the morning to avoid brief rain bursts.",
                ("Light rain poncho", "Hydration bottle", "Sunscreen"),
            ),
            "autumn": WeatherProfile(
                30.0, 23.0, "Warm tropical breezes with occasional showers", 40,
                "Check local coastal advisories during early autumn.",
                ("Compact umbrella", "Quick-dry beachwear", "Insect repellent"),
            ),
        },
        flights=(
            FlightRecord("FL-CUN-101", "AeroSol Budget", 1, 7.2, 320.0, "Economy"),
            FlightRecord("FL-CUN-102", "Pacific Wings", 0, 5.1, 460.0, "Main Cabin"),
            FlightRecord("FL-CUN-103", "SkyPremier Air", 0, 5.0, 690.0, "Premium Economy"),
        ),
        hotels=(
            HotelRecord("HT-CUN-201", "Coral Breeze Inn", 3.5, "Downtown Cancun", 85.0, ("Pool", "Free Wi-Fi", "Breakfast")),
            HotelRecord("HT-CUN-202", "Playa Azul Resort", 4.2, "Hotel Zone", 155.0, ("Beachfront", "Pool", "Airport Shuttle")),
            HotelRecord("HT-CUN-203", "Grand Riviera Palace", 5.0, "Punta Cancun", 290.0, ("All-Inclusive", "Private Beach", "Spa")),
        ),
    ),
    "bali": DestinationRecord(
        name="Bali",
        country="Indonesia",
        category="beach",
        highlights=(
            "Uluwatu cliffside sunset & surf beaches",
            "Tegallalang rice terraces & Ubud wellness",
            "Nusa Penida coral reef excursion",
        ),
        best_months=("May", "June", "July", "August", "September"),
        daily_activity_usd=55.0,
        weather_by_season={
            "winter": WeatherProfile(
                30.0, 24.0, "Tropical monsoon showers with warm breaks", 70,
                "Wet season: expect daily tropical rain; pair beach mornings with spa/cultural afternoons.",
                ("Lightweight rain jacket", "Waterproof sandals", "Dry bag"),
            ),
            "spring": WeatherProfile(
                31.0, 24.0, "Transitioning to dry season, mostly sunny", 35,
                "Pleasant warmth with lush green landscapes.",
                ("Sun hat", "Light cotton wear", "Mosquito repellent"),
            ),
            "summer": WeatherProfile(
                29.0, 22.0, "Dry, sunny, and breezy (peak season)", 15,
                "Best beach and surf conditions of the year.",
                ("Reef-safe sunscreen", "Beachwear", "Light evening layer"),
            ),
            "autumn": WeatherProfile(
                30.0, 23.0, "Warm and mostly clear with light late-season showers", 30,
                "Great shoulder-season value and warm ocean temperatures.",
                ("Sunglasses", "Breathable clothing", "Compact umbrella"),
            ),
        },
        flights=(
            FlightRecord("FL-DPS-101", "Pacific Connect", 1, 19.5, 680.0, "Economy"),
            FlightRecord("FL-DPS-102", "StarAsia Airways", 1, 17.8, 890.0, "Main Cabin"),
            FlightRecord("FL-DPS-103", "Horizon Express", 1, 16.5, 1250.0, "Premium Economy"),
        ),
        hotels=(
            HotelRecord("HT-DPS-201", "Seminyak Garden Villas", 3.8, "Seminyak", 70.0, ("Pool", "Breakfast", "Wi-Fi")),
            HotelRecord("HT-DPS-202", "Uluwatu Cliffside Suites", 4.5, "Uluwatu", 145.0, ("Infinity Pool", "Ocean View", "Spa")),
            HotelRecord("HT-DPS-203", "Nusa Dua Sanctuary Resort", 5.0, "Nusa Dua", 280.0, ("Private Beach", "Fine Dining", "Butler")),
        ),
    ),
    "maui": DestinationRecord(
        name="Maui",
        country="USA",
        category="beach",
        highlights=(
            "Ka'anapali Beach & Molokini Crater snorkeling",
            "Road to Hana waterfalls & black sand beach",
            "Haleakala sunrise viewpoint",
        ),
        best_months=("April", "May", "September", "October", "November"),
        daily_activity_usd=95.0,
        weather_by_season={
            "winter": WeatherProfile(
                26.0, 18.0, "Mild tropical sun with passing coastal showers", 35,
                "Peak whale-watching season; light windbreaker recommended for evenings.",
                ("Swimwear", "Light windbreaker", "Binoculars"),
            ),
            "spring": WeatherProfile(
                27.0, 19.0, "Sunny trade winds and calm bays", 20,
                "Excellent all-around beach and snorkeling conditions.",
                ("Reef-safe sunscreen", "Snorkel gear", "Walking shoes"),
            ),
            "summer": WeatherProfile(
                29.0, 21.0, "Warm, bright, and dry along leeward beaches", 15,
                "Calm ocean mornings ideal for kayaking and paddleboarding.",
                ("Sun hat", "Polarized sunglasses", "Hydration pack"),
            ),
            "autumn": WeatherProfile(
                28.0, 20.0, "Warm water and lower crowds", 20,
                "Warmest ocean temperatures with comfortable coastal breezes.",
                ("Beach sandals", "Light jacket for Haleakala", "Sunscreen"),
            ),
        },
        flights=(
            FlightRecord("FL-OGG-101", "IslandHop Air", 1, 7.5, 420.0, "Economy"),
            FlightRecord("FL-OGG-102", "Aloha Direct", 0, 5.4, 580.0, "Main Cabin"),
            FlightRecord("FL-OGG-103", "Pacific First", 0, 5.3, 920.0, "First Class"),
        ),
        hotels=(
            HotelRecord("HT-OGG-201", "Kihei Surf Lodge", 3.6, "South Kihei", 165.0, ("Beach Access", "Free Parking", "Kitchenette")),
            HotelRecord("HT-OGG-202", "Ka'anapali Ocean Retreat", 4.4, "Ka'anapali", 275.0, ("Beachfront", "Resort Pool", "Luau")),
            HotelRecord("HT-OGG-203", "Wailea Grand Villas", 5.0, "Wailea", 450.0, ("Luxury Spa", "Oceanfront", "Golf")),
        ),
    ),
    # =========================================================================
    # MOUNTAIN DESTINATIONS (Budget -> Mid-range -> Premium)
    # =========================================================================
    "denver": DestinationRecord(
        name="Denver",
        country="USA",
        category="mountain",
        highlights=(
            "Rocky Mountain National Park alpine lakes",
            "Red Rocks Amphitheatre & foothills trails",
            "Estes Park scenic gondola & mountain town",
        ),
        best_months=("June", "July", "August", "September", "February"),
        daily_activity_usd=70.0,
        weather_by_season={
            "winter": WeatherProfile(
                7.0, -7.0, "Crisp sunshine with mountain snowfall", 30,
                "Great ski season in nearby Rockies; pack thermal layers for freezing nights.",
                ("Insulated ski jacket", "Thermal base layers", "Waterproof boots"),
            ),
            "spring": WeatherProfile(
                16.0, 2.0, "Mild sunny days with occasional spring snow flurries", 35,
                "High-altitude trails may retain snow; check park road openings.",
                ("Layered fleece", "Hiking boots", "Windproof shell"),
            ),
            "summer": WeatherProfile(
                29.0, 14.0, "Sunny mornings with brief alpine afternoon storms", 25,
                "Start mountain hikes early to descend before afternoon thunderclouds.",
                ("Daypack", "Reusable water bottle", "Light rain shell"),
            ),
            "autumn": WeatherProfile(
                18.0, 3.0, "Clear golden skies and crisp mountain air", 15,
                "Prime golden aspen foliage viewing across mountain passes.",
                ("Warm sweater", "Hiking shoes", "Sunglasses"),
            ),
        },
        flights=(
            FlightRecord("FL-DEN-101", "Summit LowCost", 0, 2.6, 190.0, "Economy"),
            FlightRecord("FL-DEN-102", "Continental Sky", 0, 2.5, 295.0, "Main Cabin"),
            FlightRecord("FL-DEN-103", "Alpine Jet", 0, 2.4, 480.0, "Business"),
        ),
        hotels=(
            HotelRecord("HT-DEN-201", "Foothills Pine Lodge", 3.5, "Golden / Foothills", 95.0, ("Breakfast", "Parking", "Trail Access")),
            HotelRecord("HT-DEN-202", "Estes Alpine Chalet", 4.3, "Estes Park", 170.0, ("Mountain View", "Hot Tub", "Fireplace")),
            HotelRecord("HT-DEN-203", "Summit Peak Resort", 4.9, "Vail / Rockies", 320.0, ("Ski-In/Out", "Heated Pool", "Spa")),
        ),
    ),
    "banff": DestinationRecord(
        name="Banff",
        country="Canada",
        category="mountain",
        highlights=(
            "Lake Louise & Moraine Lake glacial waters",
            "Banff Gondola up Sulphur Mountain",
            "Johnston Canyon waterfalls & Banff Upper Hot Springs",
        ),
        best_months=("June", "July", "August", "September", "January"),
        daily_activity_usd=80.0,
        weather_by_season={
            "winter": WeatherProfile(
                -3.0, -14.0, "Snowy winter wonderland", 40,
                "Sub-zero alpine temperatures ideal for skiing and hot springs.",
                ("Heavy down parka", "Snow boots", "Gloves & beanie"),
            ),
            "spring": WeatherProfile(
                11.0, -2.0, "Cool and crisp with melting snowpack", 35,
                "Lakes thaw late May; bring waterproof hiking boots.",
                ("Waterproof jacket", "Fleece mid-layer", "Trekking shoes"),
            ),
            "summer": WeatherProfile(
                22.0, 7.0, "Cool, sunny alpine days", 25,
                "Peak hiking and turquoise-lake season; evenings remain chilly.",
                ("Layered hiking gear", "Rain shell", "Bear spray rental"),
            ),
            "autumn": WeatherProfile(
                10.0, -1.0, "Crisp air with golden larch trees", 25,
                "Early snow possible at high elevation; dress in warm layers.",
                ("Insulated vest", "Warm hat", "Sturdy boots"),
            ),
        },
        flights=(
            FlightRecord("FL-YYC-101", "NorthStar Budget", 1, 5.2, 340.0, "Economy"),
            FlightRecord("FL-YYC-102", "Maple Air", 0, 3.1, 470.0, "Main Cabin"),
            FlightRecord("FL-YYC-103", "Glacier Express Air", 0, 3.0, 720.0, "Premium Economy"),
        ),
        hotels=(
            HotelRecord("HT-YYC-201", "Canmore Timber Inn", 3.6, "Canmore", 115.0, ("Mountain View", "Wi-Fi", "Shuttle")),
            HotelRecord("HT-YYC-202", "Bow Valley Lodge", 4.4, "Banff Town", 195.0, ("Hot Springs Pass", "Fireplace", "Restaurant")),
            HotelRecord("HT-YYC-203", "Fairmont Alpine Castle", 5.0, "Banff National Park", 380.0, ("Luxury Spa", "Fine Dining", "Concierge")),
        ),
    ),
    "zermatt": DestinationRecord(
        name="Zermatt",
        country="Switzerland",
        category="mountain",
        highlights=(
            "Gornergrat railway panoramic Matterhorn views",
            "Five Lakes Alpine Trail hike",
            "Car-free Swiss village & glacier paradise cable car",
        ),
        best_months=("July", "August", "September", "January", "February"),
        daily_activity_usd=115.0,
        weather_by_season={
            "winter": WeatherProfile(
                0.0, -9.0, "Alpine snow and crisp sunny peaks", 40,
                "World-class skiing; check avalanche and lift visibility updates.",
                ("Alpine ski suit", "Thermal layers", "Snow goggles"),
            ),
            "spring": WeatherProfile(
                9.0, -1.0, "Chilly valleys with snowy high trails", 35,
                "High-elevation hiking opens late June; glacier lifts stay open.",
                ("Waterproof shell", "Warm layers", "Mountain boots"),
            ),
            "summer": WeatherProfile(
                19.0, 8.0, "Clear alpine mornings with mild afternoon breeze", 30,
                "Ideal high-alpine hiking; summit temperatures stay near freezing.",
                ("Hiking boots", "Packable down jacket", "Sunglasses"),
            ),
            "autumn": WeatherProfile(
                10.0, 1.0, "Crisp, quiet trails and early ridge frost", 25,
                "Peaceful shoulder season with sharp Matterhorn visibility.",
                ("Fleece jacket", "Gloves", "Windproof shell"),
            ),
        },
        flights=(
            FlightRecord("FL-ZRH-101", "EuroSaver Air", 1, 14.0, 640.0, "Economy"),
            FlightRecord("FL-ZRH-102", "SwissLink Direct", 0, 11.2, 890.0, "Main Cabin"),
            FlightRecord("FL-ZRH-103", "Alpine Royal", 0, 11.0, 1450.0, "Business"),
        ),
        hotels=(
            HotelRecord("HT-ZRH-201", "Matterhorn Cozy Guesthouse", 3.7, "Zermatt Village", 155.0, ("Breakfast", "Mountain Balcony", "Wi-Fi")),
            HotelRecord("HT-ZRH-202", "Alpine Panorama Hotel", 4.5, "Bahnhofstrasse", 265.0, ("Sauna", "Half-Board", "Matterhorn View")),
            HotelRecord("HT-ZRH-203", "Grand Glacier Chalet", 5.0, "Riffelalp", 460.0, ("Luxury Spa", "Ski-In/Out", "Michelin Dining")),
        ),
    ),
    # =========================================================================
    # CITY DESTINATIONS (Budget -> Mid-range -> Premium)
    # =========================================================================
    "lisbon": DestinationRecord(
        name="Lisbon",
        country="Portugal",
        category="city",
        highlights=(
            "Historic Alfama Tram 28 & hilltop miradouros",
            "Belem Tower & pastel de nata bakery trail",
            "Sintra fairytale palaces rail day trip",
        ),
        best_months=("April", "May", "June", "September", "October"),
        daily_activity_usd=60.0,
        weather_by_season={
            "winter": WeatherProfile(
                15.0, 9.0, "Mild Atlantic air with occasional rain", 40,
                "Comfortable sightseeing weather without freezing temperatures.",
                ("Waterproof trench coat", "Grip walking shoes", "Compact umbrella"),
            ),
            "spring": WeatherProfile(
                21.0, 12.0, "Sunny and pleasantly warm", 20,
                "Ideal cobblestone walking weather with blooming jacarandas.",
                ("Comfortable sneakers", "Light cardigan", "Sunglasses"),
            ),
            "summer": WeatherProfile(
                28.0, 18.0, "Warm, dry, and breezy", 5,
                "Bright sunshine all day; take tram or ferry breaks midday.",
                ("Breathable clothing", "Sunscreen", "Refillable bottle"),
            ),
            "autumn": WeatherProfile(
                22.0, 14.0, "Mild golden sunshine and crisp evenings", 25,
                "Excellent shoulder season with fewer queues at museums.",
                ("Light jacket", "Walking shoes", "Daypack"),
            ),
        },
        flights=(
            FlightRecord("FL-LIS-101", "Atlantic Value", 1, 13.5, 490.0, "Economy"),
            FlightRecord("FL-LIS-102", "Iberia Direct", 0, 10.8, 680.0, "Main Cabin"),
            FlightRecord("FL-LIS-103", "EuroStar Comfort", 0, 10.6, 1020.0, "Premium Economy"),
        ),
        hotels=(
            HotelRecord("HT-LIS-201", "Baixa Heritage Inn", 3.6, "Baixa", 95.0, ("Central Location", "Breakfast", "Wi-Fi")),
            HotelRecord("HT-LIS-202", "Chiado Boutique Hotel", 4.4, "Chiado", 165.0, ("Rooftop Terrace", "Metro Access", "Breakfast")),
            HotelRecord("HT-LIS-203", "Avenida Palace Suites", 5.0, "Avenida da Liberdade", 310.0, ("Historic Luxury", "Concierge", "Spa")),
        ),
    ),
    "tokyo": DestinationRecord(
        name="Tokyo",
        country="Japan",
        category="city",
        highlights=(
            "Asakusa Senso-ji Temple & Meiji Shrine",
            "Shibuya Crossing, Harajuku & digital art museums",
            "Tsukiji outer market food tour & Shinjuku night views",
        ),
        best_months=("March", "April", "May", "October", "November"),
        daily_activity_usd=85.0,
        weather_by_season={
            "winter": WeatherProfile(
                10.0, 2.0, "Crisp, clear skies with Mount Fuji visibility", 15,
                "Dry winter sunshine makes city walking effortless.",
                ("Warm wool coat", "Scarf", "Comfortable walking shoes"),
            ),
            "spring": WeatherProfile(
                19.0, 10.0, "Mild and pleasant (cherry blossom season)", 30,
                "Popular season; carry a light umbrella for spring showers.",
                ("Light trench coat", "Compact umbrella", "Sneakers"),
            ),
            "summer": WeatherProfile(
                31.0, 24.0, "Hot and humid with occasional rain", 50,
                "Balance indoor museums and evening markets to stay cool.",
                ("Breathable fabrics", "Portable fan", "UV umbrella"),
            ),
            "autumn": WeatherProfile(
                20.0, 12.0, "Comfortable temperatures and autumn foliage", 25,
                "One of the best times for city parks and day trips.",
                ("Light sweater", "Walking shoes", "Crossbody bag"),
            ),
        },
        flights=(
            FlightRecord("FL-TYO-101", "Pacific Budget Air", 1, 13.8, 690.0, "Economy"),
            FlightRecord("FL-TYO-102", "Nippon Direct", 0, 11.1, 940.0, "Main Cabin"),
            FlightRecord("FL-TYO-103", "Sakura Premier", 0, 11.0, 1490.0, "Premium Economy"),
        ),
        hotels=(
            HotelRecord("HT-TYO-201", "Asakusa Modern Business Hotel", 3.5, "Asakusa", 90.0, ("Near Subway", "Fast Wi-Fi", "Laundry")),
            HotelRecord("HT-TYO-202", "Shinjuku Skyline Hotel", 4.3, "Shinjuku", 180.0, ("City View", "Breakfast", "Station Access")),
            HotelRecord("HT-TYO-203", "Ginza Imperial Tower", 5.0, "Ginza", 360.0, ("Luxury Spa", "Michelin Dining", "Concierge")),
        ),
    ),
    "new york": DestinationRecord(
        name="New York",
        country="USA",
        category="city",
        highlights=(
            "Central Park, Metropolitan Museum & Fifth Avenue",
            "Brooklyn Bridge walk, DUMBO & High Line",
            "Broadway theater district & neighborhood food crawl",
        ),
        best_months=("April", "May", "June", "September", "October"),
        daily_activity_usd=105.0,
        weather_by_season={
            "winter": WeatherProfile(
                5.0, -2.0, "Cold and crisp with occasional snow", 35,
                "Great for museums and Broadway; pack a warm coat.",
                ("Heavy winter coat", "Gloves", "Waterproof walking boots"),
            ),
            "spring": WeatherProfile(
                18.0, 9.0, "Mild and sunny with blooming parks", 30,
                "Prime walking weather across Manhattan and Brooklyn.",
                ("Light jacket", "Comfortable sneakers", "Compact umbrella"),
            ),
            "summer": WeatherProfile(
                29.0, 21.0, "Warm and lively with occasional summer storms", 35,
                "Stay hydrated and enjoy air-conditioned museums midday.",
                ("Breathable wear", "Sunglasses", "Water bottle"),
            ),
            "autumn": WeatherProfile(
                18.0, 10.0, "Crisp, clear skies and Central Park foliage", 20,
                "Most comfortable sightseeing season of the year.",
                ("Layered sweater", "Walking shoes", "Light scarf"),
            ),
        },
        flights=(
            FlightRecord("FL-NYC-101", "Coast2Coast Value", 1, 7.4, 240.0, "Economy"),
            FlightRecord("FL-NYC-102", "Metro Direct Air", 0, 5.5, 360.0, "Main Cabin"),
            FlightRecord("FL-NYC-103", "Empire Express", 0, 5.4, 640.0, "Business"),
        ),
        hotels=(
            HotelRecord("HT-NYC-201", "Long Island City Pod Hotel", 3.5, "Queens / 1 stop to Midtown", 135.0, ("Subway Access", "Wi-Fi", "Gym")),
            HotelRecord("HT-NYC-202", "Midtown Bryant Boutique", 4.3, "Midtown Manhattan", 235.0, ("Central", "Rooftop Bar", "Fitness")),
            HotelRecord("HT-NYC-203", "Central Park Grand Hotel", 5.0, "Upper East Side", 440.0, ("Park View", "Luxury Spa", "Concierge")),
        ),
    ),
}


def resolve_destination(name: str) -> DestinationRecord | None:
    """Case-insensitive destination lookup supporting minor formatting variations."""
    normalized = name.strip().lower()
    if normalized in TRAVEL_CATALOG:
        return TRAVEL_CATALOG[normalized]
    for key, record in TRAVEL_CATALOG.items():
        if normalized in key or key in normalized or normalized == record.name.lower():
            return record
    return None


def resolve_season(travel_month: str) -> str:
    """Map month name to season key, defaulting to summer when unrecognized."""
    return MONTH_TO_SEASON.get(travel_month.strip().lower(), "summer")
