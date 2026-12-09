/** Small browser plugin host. Dependencies are service names, not import paths. */
export class PluginRuntime {
  constructor(services = {}) {
    this.services = new Map(Object.entries(services));
    this.plugins = [];
  }
  async start(definitions) {
    const pending = [...definitions];
    if (new Set(pending.map(p => p.name)).size !== pending.length) throw new Error('Duplicate browser plugin name');
    while (pending.length) {
      const index = pending.findIndex(p => (p.inject || []).every(key => this.services.has(key)));
      if (index < 0) {
        await this.dispose();
        throw new Error(`Missing or cyclic browser plugin dependencies: ${pending.map(p => p.name).join(', ')}`);
      }
      const plugin = pending.splice(index, 1)[0], cleanup = [];
      const ctx = {
        get: key => {
          if (!(plugin.inject || []).includes(key)) throw new Error(`${plugin.name} did not declare ${key}`);
          return this.services.get(key);
        },
        provide: (key, value) => {
          if (this.services.has(key)) throw new Error(`Service already provided: ${key}`);
          this.services.set(key, value);
          cleanup.push(() => this.services.delete(key));
        },
        onDispose: fn => cleanup.push(fn),
        slot: (name, node) => {
          const target = document.querySelector(`[data-slot="${name}"]`);
          if (!target) throw new Error(`Unknown slot: ${name}`);
          target.append(node); cleanup.push(() => node.remove());
        },
      };
      try {
        const dispose = await plugin.apply(ctx);
        if (typeof dispose === 'function') cleanup.push(dispose);
        this.plugins.push({name: plugin.name, cleanup});
      } catch (error) {
        for (const fn of cleanup.reverse()) await fn();
        await this.dispose();
        throw error;
      }
    }
  }
  async dispose() {
    for (const plugin of this.plugins.reverse()) for (const fn of plugin.cleanup.reverse()) await fn();
    this.plugins = [];
  }
}
