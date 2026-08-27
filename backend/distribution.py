"""
Stochastic Distribution and Anti-Timing Heuristic Modules.
Implements Dirichlet/randomized amount splitting for Step 5 (avoiding round number heuristics)
and Gaussian time delays between workflow steps.
"""
import asyncio
from decimal import Decimal, ROUND_HALF_EVEN, ROUND_FLOOR
import logging
import math
import random
from typing import Callable, Dict, List, Optional, Tuple

from backend.config import CONFIG, TimingConfig
from backend.crypto_client import BTC_DECIMAL_PLACES, btc_to_satoshis, satoshis_to_btc

logger = logging.getLogger("Distribution")


def generate_random_distribution_shares(
    count: int = 5,
    min_pct: Decimal = Decimal("0.05"),  # Minimum 5% per address to prevent dust
) -> List[Decimal]:
    """
    Generates `count` stochastic non-round percentage shares using Dirichlet-like sampling.
    Guarantees:
      - share_i >= min_pct
      - sum(shares) == Decimal('1.00000000')
      - Shares are non-round to defeat amount clustering heuristics.
    """
    if count <= 0:
        raise ValueError("Address count must be positive.")
    if min_pct * Decimal(count) >= Decimal("1.0"):
        raise ValueError(f"Minimum percentage {min_pct} * {count} exceeds 100%.")

    # Available variable pool after allocating baseline minimums
    remaining_pool = Decimal("1.0") - (min_pct * Decimal(count))

    # Generate exponential random variables (equivalent to Dirichlet distribution with uniform alpha)
    raw_weights = [random.expovariate(1.0) for _ in range(count)]
    total_weight = sum(raw_weights)

    shares: List[Decimal] = []
    accumulated = Decimal("0")

    for i in range(count - 1):
        fraction = Decimal(str(raw_weights[i] / total_weight))
        variable_share = (remaining_pool * fraction).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_EVEN)
        full_share = min_pct + variable_share
        shares.append(full_share)
        accumulated += full_share

    # Last share takes the exact residual to guarantee 1.00000000 sum
    last_share = Decimal("1.0") - accumulated
    shares.append(last_share)

    # Shuffle to ensure position independence
    random.shuffle(shares)
    return shares


def split_btc_amount_randomly(
    total_btc: Decimal,
    destination_addresses: List[str],
    min_pct: Decimal = Decimal("0.05"),
) -> Dict[str, Decimal]:
    """
    Splits total_btc among destination_addresses with random non-round amounts.
    Guarantees exact sum equality in satoshis down to 1 satoshi precision.
    """
    count = len(destination_addresses)
    if count == 0:
        raise ValueError("At least one destination address is required.")
    if total_btc <= Decimal("0"):
        raise ValueError("Total BTC amount must be positive.")

    total_sats = btc_to_satoshis(total_btc)
    if total_sats < count:
        raise ValueError(f"Amount too low ({total_sats} sats) to split across {count} addresses.")

    shares = generate_random_distribution_shares(count, min_pct=min_pct)
    
    distribution: Dict[str, Decimal] = {}
    allocated_sats = 0
    sat_amounts: List[int] = []

    for i in range(count - 1):
        sats = int((Decimal(total_sats) * shares[i]).quantize(Decimal("1"), rounding=ROUND_FLOOR))
        sat_amounts.append(sats)
        allocated_sats += sats

    # Final address gets exact remainder
    final_sats = total_sats - allocated_sats
    sat_amounts.append(final_sats)

    # If rounding created zero or negative for the final output, redistribute
    if final_sats <= 0:
        # Fallback even distribution with 1 sat noise
        even_sats = total_sats // count
        sat_amounts = [even_sats] * count
        sat_amounts[0] += (total_sats - sum(sat_amounts))

    for addr, sats in zip(destination_addresses, sat_amounts):
        distribution[addr] = satoshis_to_btc(sats)

    # Verify invariant
    computed_sum_sats = sum(btc_to_satoshis(amt) for amt in distribution.values())
    if computed_sum_sats != total_sats:
        raise ArithmeticError(f"Split satoshi mismatch: expected {total_sats}, got {computed_sum_sats}")

    return distribution


# ==============================================================================
# GAUSSIAN DELAY GENERATOR
# ==============================================================================

def calculate_gaussian_delay(config: Optional[TimingConfig] = None) -> float:
    """
    Draws a random delay in seconds from a Gaussian normal distribution N(mu, sigma),
    clamped to [min_delay, max_delay].
    """
    cfg = config or CONFIG.timing
    if not cfg.enabled:
        return 0.0

    raw_delay = random.gauss(cfg.mean_delay_seconds, cfg.std_dev_delay_seconds)
    clamped_delay = max(cfg.min_delay_seconds, min(cfg.max_delay_seconds, raw_delay))
    return round(clamped_delay, 2)


async def async_gaussian_delay(
    step_name: str,
    config: Optional[TimingConfig] = None,
    progress_callback: Optional[Callable[[str, float, float], None]] = None,
    stop_event: Optional[asyncio.Event] = None,
) -> float:
    """
    Asynchronously sleeps for a Gaussian random duration.
    Periodically notifies progress_callback(step_name, elapsed, total).
    Can be aborted if stop_event is triggered.
    """
    delay_seconds = calculate_gaussian_delay(config)
    logger.info(f"Applying Gaussian delay of {delay_seconds:.2f}s before '{step_name}' to defeat timing heuristics.")

    if delay_seconds <= 0:
        return 0.0

    interval = 0.5
    elapsed = 0.0

    while elapsed < delay_seconds:
        if stop_event and stop_event.is_set():
            logger.warning(f"Gaussian delay for '{step_name}' interrupted by stop signal.")
            break

        step_sleep = min(interval, delay_seconds - elapsed)
        await asyncio.sleep(step_sleep)
        elapsed += step_sleep

        if progress_callback:
            progress_callback(step_name, elapsed, delay_seconds)

    return delay_seconds
