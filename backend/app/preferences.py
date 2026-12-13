from langgraph.store.memory import InMemoryStore

preference_store = InMemoryStore()


def get_currency_preference(preference_id: str | None) -> str | None:
    if not preference_id:
        return None
    item = preference_store.get(("user_preferences", preference_id), "settings")
    if item is None:
        return None
    currency = item.value.get("currency")
    return currency if isinstance(currency, str) else None


def save_currency_preference(preference_id: str | None, currency: str) -> None:
    if preference_id:
        preference_store.put(
            ("user_preferences", preference_id),
            "settings",
            {"currency": currency},
        )
