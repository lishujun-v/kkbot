def configure_model(store, value):
    name = value["provider"]
    names = {p['name'] for p in store.providers()['providers']}
    if name in names:
        name = name + '-' + str(len(names) + 1)
    provider = store.save_provider({"name": name, "provider": value["provider"],
                                    "base_url": value["base_url"], "api_key": value["api_key"]})["providers"][-1]
    return store.save_profile({"provider_id": provider["id"], "model": value["model"]})
