"""A small async plugin runtime inspired by Cordis.

Services and listeners belong to the plugin that registered them. Consumers
are suspended when a required provider disappears and restarted when it returns.
"""
from __future__ import annotations

import asyncio
import inspect
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Protocol


class PluginError(RuntimeError):
    """A plugin or runtime contract was violated."""


class CleanupError(PluginError):
    def __init__(self, errors: list[BaseException]):
        self.errors = errors
        super().__init__('; '.join(str(error) for error in errors))


class State(str, Enum):
    PENDING = 'pending'
    LOADING = 'loading'
    ACTIVE = 'active'
    FAILED = 'failed'
    UNLOADING = 'unloading'
    DISPOSED = 'disposed'


class Plugin(Protocol):
    name: str
    requires: tuple[str, ...]

    async def setup(self, ctx: Context) -> None: ...


async def _await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


@dataclass(eq=False)
class Fiber:
    name: str
    plugin: Plugin
    requires: tuple[str, ...]
    state: State = State.PENDING
    error: BaseException | None = None
    _cleanups: list[Callable[[], Any]] = field(default_factory=list, repr=False)
    _provided: set[str] = field(default_factory=set, repr=False)


class Context:
    """Plugin-scoped access to services, events and managed cleanup."""
    def __init__(self, runtime: Runtime, fiber: Fiber):
        self._runtime, self._fiber = runtime, fiber

    def _check(self) -> None:
        if self._fiber.state not in (State.LOADING, State.ACTIVE):
            raise PluginError(f'{self._fiber.name}: registration outside active lifecycle')

    def snapshot(self) -> dict:
        """Describe plugin metadata and dependencies, without service values."""
        return self._runtime.snapshot()

    async def mount(self, plugin):
        """Mount a plugin from an active lifecycle management service."""
        self._check()
        return await self._runtime.mount(plugin)

    async def unmount(self, name):
        self._check()
        return await self._runtime.unmount(name)

    def pending(self):
        return self._runtime.pending()

    def get(self, name: str) -> Any:
        if name not in self._fiber.requires and name not in self._fiber._provided:
            raise PluginError(f'{self._fiber.name}: undeclared service dependency {name!r}')
        try:
            return self._runtime._services[name][1]
        except KeyError as exc:
            raise PluginError(f'Service {name!r} is unavailable') from exc

    def effect(self, cleanup: Callable[[], Any]) -> None:
        """Register an already-acquired resource's cleanup (sync or async)."""
        self._check()
        if not callable(cleanup):
            raise TypeError('cleanup must be callable')
        self._fiber._cleanups.append(cleanup)

    def provide(self, name: str, service: Any) -> None:
        self._check()
        if not isinstance(name, str) or not name:
            raise ValueError('service name must be a nonempty string')
        declared = getattr(self._fiber.plugin, 'provides', None)
        if declared is not None and name not in declared:
            raise PluginError(f'{self._fiber.name}: undeclared provided service {name!r}')
        if name in self._runtime._services:
            raise PluginError(f'Service {name!r} already has a provider')
        self._runtime._services[name] = (self._fiber, service)
        self._fiber._provided.add(name)

        def remove() -> None:
            self._runtime._services.pop(name, None)
            self._fiber._provided.discard(name)
        self.effect(remove)

    def on(self, event: str, listener: Callable[..., Any]) -> Callable[[], None]:
        self._check()
        if not isinstance(event, str) or not event or not callable(listener):
            raise ValueError('event and callable listener are required')
        listeners = self._runtime._listeners.setdefault(event, [])
        entry = (self._fiber, listener)
        listeners.append(entry)
        removed = False
        def remove() -> None:
            nonlocal removed
            if not removed and entry in listeners:
                listeners.remove(entry)
            removed = True
            if not listeners and self._runtime._listeners.get(event) is listeners:
                self._runtime._listeners.pop(event, None)
        self.effect(remove)
        return remove

    async def serial(self, event: str, *args: Any) -> list[Any]:
        return await self._runtime.serial(event, *args)

    async def parallel(self, event: str, *args: Any) -> list[Any]:
        return await self._runtime.parallel(event, *args)

    async def waterfall(self, event: str, final: Callable[[], Any], *args: Any) -> Any:
        return await self._runtime.waterfall(event, final, *args)


class Runtime:
    """Own plugins in one asyncio event loop; lifecycle operations are serialized.

    Plugins may register capabilities during setup, but setup and cleanup must
    not recursively call mount, unmount, or close on this runtime.
    """
    def __init__(self) -> None:
        self._fibers: dict[str, Fiber] = {}
        self._services: dict[str, tuple[Fiber, Any]] = {}
        self._listeners: dict[str, list[tuple[Fiber, Callable[..., Any]]]] = {}
        self._lock = asyncio.Lock()
        self._lifecycle_owner: asyncio.Task | None = None
        self._closed = False

    def _guard(self) -> None:
        if asyncio.current_task() is self._lifecycle_owner:
            raise PluginError('Recursive lifecycle operations are not supported')
        if self._closed:
            raise PluginError('Runtime is closed')

    async def mount(self, plugin: Plugin) -> Fiber:
        self._guard()
        async with self._lock:
            if self._closed:
                raise PluginError('Runtime is closed')
            name = getattr(plugin, 'name', None)
            requires = getattr(plugin, 'inject', getattr(plugin, 'requires', ()))
            if not isinstance(name, str) or not name or not callable(getattr(plugin, 'setup', None)):
                raise PluginError('Plugin must have a name and setup method')
            if not isinstance(requires, (tuple, list)) or any(not isinstance(x, str) or not x for x in requires):
                raise PluginError(f'{name}: requires must be a sequence of service names')
            if len(set(requires)) != len(requires) or name in self._fibers:
                raise PluginError(f'{name}: duplicate plugin or dependency')
            fiber = Fiber(name, plugin, tuple(requires))
            self._fibers[name] = fiber
            self._lifecycle_owner = asyncio.current_task()
            try:
                await self._activate_ready()
            finally:
                self._lifecycle_owner = None
            return fiber

    async def _activate_ready(self) -> None:
        while True:
            ready = next((f for f in self._fibers.values() if f.state == State.PENDING
                          and all(name in self._services for name in f.requires)), None)
            if ready is None:
                return
            ready.state = State.LOADING
            try:
                await _await(ready.plugin.setup(Context(self, ready)))
                declared = getattr(ready.plugin, 'provides', None)
                if declared is not None and ready._provided != set(declared):
                    raise PluginError(f'{ready.name}: provided services differ from declaration: expected {sorted(declared)}, got {sorted(ready._provided)}')
            except BaseException as exc:
                ready.error = exc
                ready.state = State.FAILED
                errors = await self._cleanup(ready)
                if errors:
                    raise CleanupError([exc, *errors]) from exc
                raise
            ready.state = State.ACTIVE

    async def _cleanup(self, fiber: Fiber) -> list[BaseException]:
        errors = []
        while fiber._cleanups:
            cleanup = fiber._cleanups.pop()
            try:
                await _await(cleanup())
            except BaseException as exc:
                errors.append(exc)
        return errors

    def get_service(self, name: str) -> Any:
        """Access an active service from the application composition root."""
        provider, service = self._services.get(name, (None, None))
        if provider is None or provider.state != State.ACTIVE:
            raise PluginError(f'Service {name!r} is unavailable')
        return service

    def pending(self) -> dict[str, tuple[str, ...]]:
        return {f.name: tuple(name for name in f.requires if name not in self._services)
                for f in self._fibers.values() if f.state == State.PENDING}

    def snapshot(self) -> dict:
        providers = {service: fiber.name for service, (fiber, _) in self._services.items()}
        for fiber in self._fibers.values():
            for service in getattr(fiber.plugin, 'provides', ()):
                providers.setdefault(service, fiber.name)
        plugins = [{'name': f.name, 'entry': f'{type(f.plugin).__module__}:{type(f.plugin).__qualname__}',
                    'state': f.state.value, 'inject': list(f.requires),
                    'provides': list(getattr(f.plugin, 'provides', ())),
                    'missing': [dep for dep in f.requires if dep not in self._services]}
                   for f in self._fibers.values()]
        edges = [{'from': providers[dep], 'to': f.name, 'service': dep}
                 for f in self._fibers.values() for dep in f.requires if dep in providers]
        return {'plugins': plugins, 'edges': edges}

    def ensure_ready(self) -> None:
        pending = self.pending()
        failed = [f.name for f in self._fibers.values() if f.state == State.FAILED]
        if pending or failed:
            raise PluginError(f'Plugins not ready: pending={pending}, failed={failed}')

    async def unmount(self, name: str) -> None:
        self._guard()
        async with self._lock:
            if self._closed:
                raise PluginError('Runtime is closed')
            if name not in self._fibers:
                raise PluginError(f'Unknown plugin {name!r}')
            fiber = self._fibers[name]
            self._lifecycle_owner = asyncio.current_task()
            try:
                # Tear down transitive consumers before withdrawing their providers.
                affected = {fiber}
                while True:
                    extra = {f for f in self._fibers.values() if f.state == State.ACTIVE
                             and f not in affected and any(
                                 self._services.get(dep, (None,))[0] in affected for dep in f.requires)}
                    if not extra:
                        break
                    affected.update(extra)
                errors = []
                consumers = affected - {fiber}
                while consumers:
                    leaf = next(f for f in consumers if not any(
                        other is not f and any(self._services.get(dep, (None,))[0] is f
                                               for dep in other.requires) for other in consumers))
                    leaf.state = State.UNLOADING
                    errors.extend(await self._cleanup(leaf))
                    leaf.state = State.PENDING
                    consumers.remove(leaf)
                fiber.state = State.UNLOADING
                errors.extend(await self._cleanup(fiber))
                fiber.state = State.DISPOSED
                del self._fibers[name]
                if errors:
                    raise CleanupError(errors)
            finally:
                self._lifecycle_owner = None

    async def close(self) -> None:
        if self._closed:
            return
        self._guard()
        async with self._lock:
            if self._closed:
                return
            self._lifecycle_owner = asyncio.current_task()
            errors = []
            try:
                active = [f for f in self._fibers.values() if f.state == State.ACTIVE]
                while active:
                    leaf = next((f for f in active if not any(
                        other is not f and any(self._services.get(dep, (None,))[0] is f for dep in other.requires)
                        for other in active)), None)
                    if leaf is None:
                        errors.append(PluginError('Circular active service dependencies'))
                        break
                    leaf.state = State.UNLOADING
                    errors.extend(await self._cleanup(leaf))
                    leaf.state = State.DISPOSED
                    active.remove(leaf)
                for fiber in self._fibers.values():
                    if fiber.state != State.DISPOSED:
                        fiber.state = State.UNLOADING
                        errors.extend(await self._cleanup(fiber))
                        fiber.state = State.DISPOSED
                self._fibers.clear()
                self._closed = True
                if errors:
                    raise CleanupError(errors)
            finally:
                self._lifecycle_owner = None

    def _callbacks(self, event: str) -> list[Callable[..., Any]]:
        return [callback for fiber, callback in self._listeners.get(event, ()) if fiber.state == State.ACTIVE]

    async def serial(self, event: str, *args: Any) -> list[Any]:
        return [await _await(callback(*args)) for callback in self._callbacks(event)]

    async def parallel(self, event: str, *args: Any) -> list[Any]:
        async def invoke(callback: Callable[..., Any]) -> Any:
            return await _await(callback(*args))
        results = await asyncio.gather(*(invoke(c) for c in self._callbacks(event)), return_exceptions=True)
        errors = [result for result in results if isinstance(result, BaseException)]
        if errors:
            raise CleanupError(errors)
        return results

    async def waterfall(self, event: str, final: Callable[[], Any], *args: Any) -> Any:
        callbacks = self._callbacks(event)
        async def dispatch(index: int) -> Any:
            if index == len(callbacks):
                return await _await(final())
            called = False
            async def next_() -> Any:
                nonlocal called
                if called:
                    raise PluginError('next() called multiple times')
                called = True
                return await dispatch(index + 1)
            return await _await(callbacks[index](*args, next_))
        return await dispatch(0)
