"""Game data: Blender recipes, goals, quests, quest lines, shops and the default inventory.
"""


# ================================================================ game data

# Blender recipes: item -> ingredients per 1 crafted (wiki order)
RECIPES = {
    "Red Extract": {"Royal Jelly": 10, "Strawberry": 50},
    "Blue Extract": {"Royal Jelly": 10, "Blueberry": 50},
    "Enzymes": {"Royal Jelly": 10, "Pineapple": 50},
    "Oil": {"Royal Jelly": 10, "Sunflower Seed": 50},
    "Glue": {"Royal Jelly": 10, "Gumdrops": 50},
    "Tropical Drink": {"Coconut": 10, "Enzymes": 2, "Oil": 2},
    "Gumdrops": {"Pineapple": 3, "Strawberry": 3, "Blueberry": 3},
    "Moon Charm": {"Royal Jelly": 1, "Pineapple": 5, "Gumdrops": 5},
    "Glitter": {"Moon Charm": 25, "Magic Bean": 1},
    "Star Jelly": {"Royal Jelly": 100, "Glitter": 3},
    "Purple Potion": {"Neonberry": 3, "Red Extract": 3, "Blue Extract": 3, "Glue": 3},
    "Soft Wax": {"Honeysuckle": 5, "Oil": 1, "Enzymes": 1, "Royal Jelly": 10},
    "Hard Wax": {"Soft Wax": 3, "Enzymes": 3, "Bitterberry": 33, "Royal Jelly": 33},
    "Swirled Wax": {"Hard Wax": 3, "Soft Wax": 9, "Purple Potion": 6, "Royal Jelly": 3333},
    "Caustic Wax": {"Hard Wax": 5, "Enzymes": 5, "Neonberry": 25, "Royal Jelly": 5252},
    "Field Dice": {"Soft Wax": 1, "Whirligig": 1, "Red Extract": 1, "Blue Extract": 1},
    "Smooth Dice": {"Field Dice": 3, "Soft Wax": 3, "Whirligig": 3, "Oil": 3},
    "Loaded Dice": {"Smooth Dice": 3, "Hard Wax": 3, "Oil": 3, "Glue": 1},
    "Super Smoothie": {"Neonberry": 3, "Star Jelly": 3, "Purple Potion": 3, "Tropical Drink": 6},
    "Turpentine": {"Super Smoothie": 10, "Caustic Wax": 10, "Star Jelly": 100, "Honeysuckle": 1000},
}

# Items you can go for: item -> what it costs (wiki, December 2026)
T = 1_000_000_000_000
TARGETS = {
    "Gummy Boots": {
        "Honey": 100_000_000_000, "Glue": 500, "Glitter": 250, "Red Extract": 250,
        "Blue Extract": 250, "Satisfying Vial": 1, "Motivating Vial": 1,
    },
    "Tide Popper": {
        "Honey": int(2.5 * T), "Blue Extract": 1500, "Stinger": 150,
        "Tropical Drink": 150, "Swirled Wax": 75, "Super Smoothie": 50, "Comforting Vial": 3,
    },
    "Dark Scythe": {
        "Honey": int(2.5 * T), "Red Extract": 1500, "Stinger": 150, "Hard Wax": 100,
        "Caustic Wax": 50, "Super Smoothie": 50, "Invigorating Vial": 3,
    },
    "Gummyballer": {
        "Honey": 10 * T, "Glue": 1500, "Gumdrops": 2000, "Caustic Wax": 50,
        "Super Smoothie": 50, "Turpentine": 5, "Satisfying Vial": 3,
    },
    "Gummy Mask": {
        "Honey": 5_000_000_000, "Glue": 250, "Enzymes": 100, "Oil": 100, "Glitter": 100, "Satisfying Vial": 1,
    },
    "Demon Mask": {
        "Honey": 5_000_000_000, "Stinger": 500, "Red Extract": 250, "Enzymes": 150, "Glue": 100,
        "Invigorating Vial": 1,
    },
    "Coconut Belt": {
        "Honey": int(7.5 * T), "Coconut": 500, "Tropical Drink": 1500, "Purple Potion": 200,
        "Hard Wax": 200, "Turpentine": 3, "Refreshing Vial": 3,
    },
    "Planter of Plenty": {
        "Honey": 100 * T, "Magic Bean": 500, "Super Smoothie": 100, "Swirled Wax": 100,
        "Caustic Wax": 100, "Turpentine": 25,
    },
}
# Goals that also need 250 quests from a quest giver: goal -> (giver, short label for its honeycomb cell)
QUESTS = {"Tide Popper": ("Bucko Bee", "Bucko quests"), "Dark Scythe": ("Riley Bee", "Riley quests")}
QUEST_CELLS = {label: goal for goal, (_giver, label) in QUESTS.items()}
QUESTS_NEEDED = 250

# Quest givers whose quests never run out: giver -> (where, milestones {quest count: what you get})
COUNTERS = {
    "Brown Bear": ("Repeats forever; every quest gives a ticket and Royal Jelly",
                   {5: "3 Field Dice", 10: "5 Micro-Converters", 20: "25 Bitterberries", 250: "250 Tickets",
                    275: "1 Gifted Gold Egg", 300: "Brown Cub Buddy skin", 750: "1 Star Treat",
                    1250: "1 Star Treat", 1750: "1 Star Treat", 2250: "1 Star Treat"}),
    "Bucko Bee": ("Blue HQ", {250: "Unlocks the Tide Popper"}),
    "Riley Bee": ("Red HQ", {250: "Unlocks the Dark Scythe"}),
    "Polar Bear": ("Repeating cooking quests", {}),
    "Honey Bee": ("Repeating quests near the Basic Bee Gate", {}),
    "Black Bear repeats": ("Start after the Mythic Egg questline", {}),
}

# What tickets and honey can buy (wiki Ticket and Royal Jelly pages, December 2026)
TICKET_PRICES = {"Royal Jelly": 6, "Stinger": 10, "Magic Bean": 20, "Gumdrops": 1 / 3}  # tickets per item
TICKET_SHOPS = {"Royal Jelly": "Royal Jelly Dispenser", "Stinger": "Stinger Shop", "Magic Bean": "Magic Bean Shop",
                "Gumdrops": "Gumdrop Shop"}
RJ_SHOP_START, RJ_SHOP_STEP, RJ_SHOP_CAP = 250_000, 10_000, 1_000_000  # Royal Jelly Shop honey price

QUESTLINES = {  # quest giver -> questline -> quest names, in order (wiki Quests page, December 2026)
    'Black Bear': {
        'To Silver Egg': [
            'Sunflower Start', 'Dandelion Deed', 'Pollen Fetcher', 'Red Request', 'Into The Blue',
            'Variety Fetcher',
        ],
        'To Gold Egg': [
            'Bamboo Boogie', 'Red Request 2', 'Cobweb Sweeper', 'Leisure Loot', 'White Pollen Wrangler',
            'Pineapple Picking', 'Pollen Fetcher 2', 'Weed Wacker', 'Red + Blue = Gold',
        ],
        'To Diamond Egg': [
            'Colorless Collection', 'Spirit of Springtime', 'Weed Wacker 2', 'Pollen Fetcher 3',
            'Lucky Landscaping', 'Azure Adventure', 'Pink Pineapples', 'Blue Mushrooms', 'Cobweb Sweeper 2',
            'Rojo-A-Go-Go', 'Pumpkin Plower', 'Pollen Fetcher 4', 'Bouncing Around Biomes', 'Blue Pineapples',
            'Rose Request', 'Search For The White Clover', 'Stomping Grounds', 'Collecting Cliffside',
            'Mountain Meandering', 'Quest Of Legends',
        ],
        'To Star Jelly': [
            'High Altitude', 'Blissfully Blue', 'Rouge Round-up', 'White As Snow', 'Solo On The Stump',
            'Colorful Craving', 'Pumpkins, Please!', 'Smorgasbord', 'Pollen Fetcher 5', 'White Clover Redux',
            'Strawberry Field Forever', 'Tasting The Sky', 'Whispy and Crispy', 'Walk Through The Woods',
            'Get Red-y', 'One Stop On The Tip Top', 'Blue Mushrooms 2', 'Pretty Pumpkins', 'Black Bear, Why?',
            'Bee A Star',
        ],
        'To Mythic Egg': [
            'Bamboo Boogie 2: Bamboo Boogaloo', 'Rocky Red Mountain', "Can't Without Ants", 'The 15 Bee Zone',
            'Bubble Trouble', 'Sweet And Sour', 'Rare Red Clover', 'Low Tier Treck', 'Okey-Pokey',
            'Pollen Fetcher 6', 'Capsaicin Collector', 'Mountain Mix', 'You Blue It', 'Variety Fetcher 2',
            'Getting Stumped', 'Weed Wacker 3', 'All-Whitey Then', 'Red Delicacy', 'Boss Battles',
            'Myth In The Making',
        ],
    },
    'Mother Bear': {
        'Quests': [
            'Treat Tutorial', 'Bonding With Bees', 'Search For A Sunflower Seed', 'The Gist Of Jellies',
            'Search For Strawberries', 'Binging On Blueberries', 'Royal Jelly Jamboree',
            'Search For Sunflower Seeds', 'Picking Out Pineapples', 'Seven To Seven', "Mother Bear's Midterm",
            'Eight To Eight', 'Sights On The Stars', 'The Family Final',
        ],
    },
    'Panda Bear': {
        'Silver Egg Quests': [
            'Lesson on Ladybugs', 'Rhino Rumble', 'Beetle Battle', 'Spider Slayer', 'Ladybug Bonker',
            'Spider Slayer 2', 'Rhino Wrecking', 'Final Showdown',
        ],
        'Gold Egg Quests': [
            'Werewolf Hunter', 'Skirmish with Scorpions', 'Mantis Massacre', 'The REAL Final Showdown',
        ],
        'Ant quests to Star Treat': [
            'Ant Arrival', 'Winged Wack Attack', 'Fire Fighter', 'Army Ant Assault', 'Colossal Combat',
            'Eager Exterminator', "Leaper Lickin'", 'Colossal Combat 2', 'Outrageous Onslaught', 'Royal Rumble',
            'Ultimate Ant Annihilation 1', 'Ultimate Ant Annihilation 2', 'Ultimate Ant Annihilation 3',
            'Ultimate Ant Annihilation 4', 'Ultimate Ant Annihilation 5',
        ],
    },
    'Science Bear': {
        'Initial Quest List': [
            'Preliminary Research', 'Biology Study', 'Proving The Hypothesis', 'Bear Botany', 'Kingdom Collection',
            'Defensive Adaptions', 'Benefits Of Technology', 'Spider Study', 'Roses And Weeds', 'Blue Review',
            'Ongoing Progress', 'Red / Blue Duality', 'Costs Of Computation', 'Pollination Practice',
            'Optimizing Abilities', 'Ready For Infrared',
        ],
        'Translator Quest List': [
            'Breaking Down Badges', 'Subsidized Agriculture', 'Meticulously Crafted', 'Smart, Not Hard',
            'Limits of Language', 'Patterns and Probability', 'Chemical Analysis', 'Mark Mechanics',
            'Meditating On Phenomenon', 'Beesperanto', 'Hive Minded Bias', 'Mushroom Measurement Monotony',
            'The Power Of Information', 'Testing Teamwork', 'Epistemological Endeavor',
        ],
    },
    'Spirit Bear': {
        'Quest List': [
            "Spirit's Starter", 'The First Offering', 'Rules of The Road', 'QR Quest', 'Pleasant Pastimes',
            "Nature's Lessons", 'The Gifts Of Life', 'Out-Questing Questions', 'Forcefully Friendly', 'Sway Away',
            'Memories of Memories', 'Beans Becoming', 'Do You Bee-lieve In Magic?',
            'The Ways Of The Winds / The Wind And Its Way', 'Beauty Duty', 'Witness Grandeur', 'Beeternity',
            'A Breath Of Blue', 'Glory Of Goo', 'Tickle The Wind', 'Rhubarb That Could Have Been',
            'Dreams Of Being A Bee', 'The Sky Over The Stump', 'Space Oblivion', 'Pollenpalooza',
            'Dancing With Stick Bug', 'Bear Without Despair', 'Spirit Spree', 'Echoing Call',
            'Spring Out Of The Mountain',
        ],
    },
    'Onett': {
        'Star Journey': [
            'Star Journey 1', 'Star Journey 2', 'Star Journey 3', 'Star Journey 4', 'Star Journey 5',
        ],
    },
}
DEFAULT_GOALS = ["Gummy Boots", "Tide Popper"]
ALL_GOALS = "All"  # craft plan focus: every chosen goal

# Inventory read from the game on 2026-12-18 (items it didn't show start at 0)
DEFAULT_INVENTORY = {
    "Honey": 2_378_764_222_550, "Blue Extract": 363, "Red Extract": 279, "Glitter": 127,
    "Glue": 510, "Stinger": 229, "Tropical Drink": 164, "Swirled Wax": 28,
    "Super Smoothie": 52, "Comforting Vial": 4, "Satisfying Vial": 1, "Motivating Vial": 1,
    "Invigorating Vial": 0, "Refreshing Vial": 0, "Purple Potion": 114, "Hard Wax": 50, "Soft Wax": 260, "Moon Charm": 1452,
    "Gumdrops": 2953, "Magic Bean": 219, "Oil": 199, "Enzymes": 138, "Royal Jelly": 16059,
    "Blueberry": 36840, "Strawberry": 6665, "Pineapple": 50658, "Sunflower Seed": 33879,
    "Bitterberry": 10468, "Neonberry": 295, "Honeysuckle": 2574,
    "Coconut": 0, "Star Jelly": 0, "Caustic Wax": 0, "Whirligig": 0,
    "Field Dice": 0, "Smooth Dice": 0, "Loaded Dice": 0, "Turpentine": 0, "Ticket": 0,
}
ITEMS = list(DEFAULT_INVENTORY)
