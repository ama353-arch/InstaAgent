"""Smart folder agents for InstaAgent."""
from instaagent.agents.ai_tools import AIToolsAgent
from instaagent.agents.wishlist import WishlistAgent
from instaagent.agents.quotes import QuotesAgent
from instaagent.agents.food import FoodAgent
from instaagent.agents.travel import TravelAgent
from instaagent.agents.custom import CustomAgent

FOLDER_AGENTS = {
    'ai_tools': AIToolsAgent,
    'wishlist': WishlistAgent,
    'quotes': QuotesAgent,
    'food': FoodAgent,
    'travel': TravelAgent,
    'custom': CustomAgent,
}

def get_agent(folder_name: str, config, db):
    """Factory: get the right agent for a folder name."""
    agent_class = FOLDER_AGENTS.get(folder_name, CustomAgent)
    return agent_class(config, db)

__all__ = ['AIToolsAgent', 'WishlistAgent', 'QuotesAgent', 'FoodAgent',
           'TravelAgent', 'CustomAgent', 'FOLDER_AGENTS', 'get_agent']
