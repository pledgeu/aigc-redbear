class ProviderExecutionLost(Exception):
    """Another worker owns this task; stop without submitting or settling it."""
