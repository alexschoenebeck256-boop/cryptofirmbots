"""Small indicator set used by the paper desk."""


def sma(values: list[float], period: int) -> float:
    if period <= 0:
        raise ValueError("period must be positive")
    if len(values) < period:
        raise ValueError("not enough values for SMA")
    window = values[-period:]
    return sum(window) / period


def rsi(values: list[float], period: int = 14) -> float:
    if period <= 0:
        raise ValueError("period must be positive")
    if len(values) < period + 1:
        return 50.0
    gains = 0.0
    losses = 0.0
    start = len(values) - period
    for index in range(start, len(values)):
        delta = values[index] - values[index - 1]
        if delta >= 0:
            gains += delta
        else:
            losses -= delta
    if losses == 0:
        return 100.0
    average_gain = gains / period
    average_loss = losses / period
    relative_strength = average_gain / average_loss
    return 100.0 - (100.0 / (1.0 + relative_strength))
