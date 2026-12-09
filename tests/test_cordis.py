import asyncio
import unittest

from kkbot.cordis import CleanupError, PluginError, Runtime, State


class Plugin:
    def __init__(self, name, requires=(), setup=None):
        self.name, self.requires = name, requires
        self._setup = setup or (lambda ctx: None)

    async def setup(self, ctx):
        result = self._setup(ctx)
        if asyncio.iscoroutine(result):
            await result


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.runtime = Runtime()

    async def asyncTearDown(self):
        await self.runtime.close()

    async def test_pending_late_provider_and_reverse_dependency_cleanup(self):
        order = []
        def consumer(ctx):
            self.assertEqual(ctx.get('clock'), 42)
            ctx.effect(lambda: order.append('consumer'))
        f = await self.runtime.mount(Plugin('consumer', ('clock',), consumer))
        self.assertEqual(f.state, State.PENDING)
        self.assertEqual(self.runtime.pending(), {'consumer': ('clock',)})
        with self.assertRaises(PluginError):
            self.runtime.ensure_ready()
        def provider(ctx):
            ctx.provide('clock', 42)
            ctx.effect(lambda: order.append('provider'))
        await self.runtime.mount(Plugin('provider', setup=provider))
        self.runtime.ensure_ready()
        self.assertEqual(f.state, State.ACTIVE)
        await self.runtime.unmount('provider')
        self.assertEqual(f.state, State.PENDING)
        await self.runtime.mount(Plugin('provider', setup=provider))
        self.assertEqual(f.state, State.ACTIVE)
        await self.runtime.close()
        self.assertEqual(order, ['consumer', 'provider', 'consumer', 'provider'])

    async def test_snapshot_reports_only_metadata_and_direct_service_edges(self):
        class Provider:
            name = 'source'
            inject = ()
            provides = ('service.a',)
            def setup(self, ctx): ctx.provide('service.a', 'private value')
        class Consumer:
            name = 'consumer'
            inject = ('service.a',)
            provides = ()
            def setup(self, ctx): self.asserted = ctx.get('service.a')
        await self.runtime.mount(Provider())
        await self.runtime.mount(Consumer())
        snapshot = self.runtime.snapshot()
        self.assertEqual(snapshot['edges'], [{'from': 'source', 'to': 'consumer', 'service': 'service.a'}])
        self.assertNotIn('private value', repr(snapshot))

    async def test_transitive_consumers_restart_with_new_provider(self):
        events = []
        class ServicePlugin:
            def __init__(self, name, inject, provides, value):
                self.name, self.inject, self.provides, self.value = name, inject, (provides,), value
            def setup(self, ctx):
                value = ctx.get(self.inject[0]) if self.inject else self.value
                ctx.provide(self.provides[0], value)
                ctx.effect(lambda: events.append(self.name))
        await self.runtime.mount(ServicePlugin('source', (), 'a', 1))
        middle = await self.runtime.mount(ServicePlugin('middle', ('a',), 'b', None))
        leaf = await self.runtime.mount(ServicePlugin('leaf', ('b',), 'c', None))
        await self.runtime.unmount('source')
        self.assertEqual(events, ['leaf', 'middle', 'source'])
        self.assertEqual((middle.state, leaf.state), (State.PENDING, State.PENDING))
        await self.runtime.mount(ServicePlugin('replacement', (), 'a', 2))
        self.assertEqual(self.runtime.get_service('c'), 2)
        self.assertEqual((middle.state, leaf.state), (State.ACTIVE, State.ACTIVE))

    async def test_setup_failure_rolls_back_and_retry(self):
        trace = []
        def bad(ctx):
            ctx.provide('tool', object())
            ctx.on('test', lambda: trace.append('listener'))
            ctx.effect(lambda: trace.append('cleanup'))
            raise ValueError('failed')
        with self.assertRaisesRegex(ValueError, 'failed'):
            await self.runtime.mount(Plugin('bad', setup=bad))
        self.assertEqual(trace, ['cleanup'])
        self.assertEqual(await self.runtime.serial('test'), [])
        await self.runtime.unmount('bad')
        await self.runtime.mount(Plugin('good', setup=lambda ctx: ctx.provide('tool', 'ok')))
        self.runtime.ensure_ready()

    async def test_cleanup_failure_does_not_stop_other_cleanup(self):
        trace = []
        def setup(ctx):
            ctx.effect(lambda: trace.append('first'))
            def fail():
                raise ValueError('cleanup failed')
            ctx.effect(fail)
            ctx.effect(lambda: trace.append('last'))
        await self.runtime.mount(Plugin('test', setup=setup))
        with self.assertRaises(CleanupError):
            await self.runtime.unmount('test')
        self.assertEqual(trace, ['last', 'first'])
        await self.runtime.mount(Plugin('test'))

    async def test_events_waterfall_short_circuit_and_unsubscribe(self):
        trace = []
        def setup(ctx):
            ctx.on('test', lambda value: trace.append(value))
            off = ctx.on('test', lambda value: trace.append(value * 2))
            off()
            off()
            async def wrap(value, next_):
                trace.append('before')
                result = await next_()
                trace.append('after')
                return result + value
            ctx.on('chain', wrap)
        await self.runtime.mount(Plugin('listener', setup=setup))
        await self.runtime.serial('test', 3)
        self.assertEqual(await self.runtime.waterfall('chain', lambda: 4, 5), 9)
        self.assertEqual(trace, [3, 'before', 'after'])
        await self.runtime.unmount('listener')
        self.assertEqual(await self.runtime.serial('test', 3), [])

    async def test_parallel_runs_all_and_reports_errors(self):
        done = []
        async def bad():
            raise ValueError('failure')
        async def good():
            await asyncio.sleep(0)
            done.append(True)
        def setup(ctx):
            ctx.on('event', bad)
            ctx.on('event', good)
        await self.runtime.mount(Plugin('events', setup=setup))
        with self.assertRaises(CleanupError):
            await self.runtime.parallel('event')
        self.assertEqual(done, [True])

    async def test_invalid_registration_and_undeclared_service(self):
        await self.runtime.mount(Plugin('provider', setup=lambda ctx: ctx.provide('secret', 1)))
        with self.assertRaisesRegex(PluginError, 'undeclared'):
            await self.runtime.mount(Plugin('consumer', setup=lambda ctx: ctx.get('secret')))
        with self.assertRaises(PluginError):
            await self.runtime.mount(Plugin('other', setup=lambda ctx: ctx.provide('secret', 2)))

    async def test_recursive_lifecycle_fails_instead_of_deadlocking(self):
        async def setup(ctx):
            await self.runtime.mount(Plugin('nested'))
        with self.assertRaisesRegex(PluginError, 'Recursive'):
            await asyncio.wait_for(self.runtime.mount(Plugin('outer', setup=setup)), 1)

    async def test_waterfall_rejects_repeated_next(self):
        async def wrapper(next_):
            await next_()
            return await next_()
        await self.runtime.mount(Plugin('wrapper', setup=lambda ctx: ctx.on('chain', wrapper)))
        with self.assertRaisesRegex(PluginError, 'multiple'):
            await self.runtime.waterfall('chain', lambda: None)
