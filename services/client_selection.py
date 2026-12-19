from __future__ import annotations


def select_clients(active_clients: list, input_fn=input, output_fn=print):
    if not active_clients:
        output_fn("No active clients exist. Set workingStatus to TRUE in the Master Sheet first.")
        return None
    while True:
        output_fn("\nSelect clients:\n")
        for index, client in enumerate(active_clients, start=1):
            output_fn(f"{index}. {client.project_client}")
        output_fn("A. All active clients")
        choice = input_fn("Select one, multiple (1,3), or A: ").strip()
        if choice.casefold() == "a": return list(active_clients)
        try:
            indexes = [int(part.strip()) for part in choice.split(",") if part.strip()]
        except ValueError:
            output_fn("Invalid selection. Use numbers separated by commas or A.")
            continue
        if not indexes or len(indexes) != len(set(indexes)) or any(index < 1 or index > len(active_clients) for index in indexes):
            output_fn("Invalid selection. Do not repeat clients and use only listed numbers.")
            continue
        return [active_clients[index - 1] for index in indexes]
