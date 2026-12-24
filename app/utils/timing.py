import logging
import time
from functools import wraps


#NOTE: By default logging log only warninig level or above
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)

logger = logging.getLogger(__name__)

def timed_node(name: str):
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            start = time.perf_counter()

            try:
                print('this is running',start)
                result = await func(*args, **kwargs)
                return result
            finally:
                elapsed = time.perf_counter() - start
                logger.info("%s: %.2fs", name, elapsed)

        return wrapper

    return decorator
