import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'conversations.dart';
import 'link.dart';
import 'schedules.dart';
import 'mobile_ui.dart';

class TaskCenter extends StatefulWidget {
  const TaskCenter(
    this.pc,
    this.chat, {
    super.key,
    this.foreground = true,
    this.history,
    this.live,
  });
  final Computer pc;
  final VoidCallback chat;
  final VoidCallback? history, live;
  final bool foreground;

  @override
  State<TaskCenter> createState() => _TaskCenterState();
}

class _TaskCenterState extends State<TaskCenter> {
  int section = 0;

  Widget content() {
    final pc = widget.pc;
    if (section == 0) {
      return TaskList(
        pc,
        widget.chat,
        history: widget.history,
        live: widget.live,
      );
    }
    if (!pc.ready) return const Center(child: Text('请先连接电脑'));
    final operation = section == 1 ? 'tasks' : 'schedules';
    final grant = section == 1 ? '允许查看电脑任务' : '允许管理定时任务';
    if (!pc.catalog.allowed.contains(operation)) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text(
            '在电脑的「设置 → 设备互联」中开启「$grant」',
            textAlign: TextAlign.center,
          ),
        ),
      );
    }
    return section == 1
        ? _ComputerTasks(
            pc,
            foreground: widget.foreground,
            key: ValueKey(pc.target?['pin']),
          )
        : Schedules(pc, key: ValueKey(pc.target?['pin']));
  }

  @override
  Widget build(BuildContext context) => Column(
    children: [
      SectionSwitch(
        labels: const ['当前会话', '电脑任务', '定时任务'],
        selected: section,
        onSelect: (index) => setState(() => section = index),
      ),
      Expanded(child: content()),
    ],
  );
}

class _ComputerTasks extends StatefulWidget {
  const _ComputerTasks(this.pc, {required this.foreground, super.key});
  final Computer pc;
  final bool foreground;

  @override
  State<_ComputerTasks> createState() => _ComputerTasksState();
}

class _ComputerTasksState extends State<_ComputerTasks> {
  Data? snapshot;
  bool failed = false;
  bool loading = false;
  Timer? refreshTimer;

  @override
  void initState() {
    super.initState();
    if (widget.foreground) startPolling();
  }

  @override
  void didUpdateWidget(covariant _ComputerTasks oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.foreground == oldWidget.foreground) return;
    if (widget.foreground) {
      startPolling();
    } else {
      refreshTimer?.cancel();
    }
  }

  void startPolling() {
    unawaited(refresh());
    refreshTimer = Timer.periodic(
      const Duration(seconds: 5),
      (_) => unawaited(refresh()),
    );
  }

  @override
  void dispose() {
    refreshTimer?.cancel();
    super.dispose();
  }

  Future<void> refresh() async {
    if (loading || !widget.foreground) return;
    loading = true;
    try {
      final data = await widget.pc.catalog.read('tasks', {});
      if (!mounted) return;
      setState(() {
        snapshot = data;
        failed = false;
      });
    } catch (_) {
      if (mounted) setState(() => failed = true);
    } finally {
      loading = false;
    }
  }

  Widget task(BuildContext context, Data item) {
    final (icon, label) = switch (item['status']) {
      'queued' => (Icons.schedule, '排队中'),
      'running' => (Icons.pending_actions, '执行中'),
      'completed' => (Icons.check_circle_outline, '已完成'),
      'failed' => (Icons.error_outline, '执行失败'),
      'cancelled' => (Icons.stop_circle_outlined, '已停止'),
      'interrupted' => (Icons.info_outline, '已中断'),
      _ => (Icons.info_outline, '状态未知'),
    };
    final stamp = DateTime.tryParse(
      '${item['ended'] ?? item['started']}',
    )?.toLocal();
    final formats = MaterialLocalizations.of(context);
    final time = stamp == null
        ? null
        : '${formats.formatShortDate(stamp)} '
              '${formats.formatTimeOfDay(TimeOfDay.fromDateTime(stamp))}';
    final preview = (item['preview'] as String? ?? '').trim();
    return ListTile(
      leading: Icon(icon),
      title: Text(
        preview.isEmpty ? '未命名任务' : preview,
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
      ),
      subtitle: time == null ? null : Text(time),
      trailing: StatusLabel(label, error: item['status'] == 'failed'),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (snapshot == null && !failed) {
      return const Center(child: CircularProgressIndicator());
    }
    final active = snapshot?['active'] as List? ?? const [];
    final recent = snapshot?['recent'] as List? ?? const [];
    return RefreshIndicator(
      onRefresh: refresh,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(16),
        children: [
          if (failed)
            ListTile(
              title: Text(snapshot == null ? '无法读取电脑任务' : '更新失败，当前为上次读取的状态'),
              trailing: TextButton(onPressed: refresh, child: const Text('重试')),
            ),
          if (snapshot != null) ...[
            const ListTile(title: Text('运行与排队'), dense: true),
            if (active.isEmpty) const ListTile(title: Text('暂无进行中的任务')),
            for (final item in active)
              Glass(
                margin: const EdgeInsets.only(bottom: 8),
                child: task(context, Map<String, dynamic>.from(item)),
              ),
            if (snapshot?['more_active'] == true)
              const ListTile(title: Text('当前展示最近 30 条进行中的任务')),
            const ListTile(title: Text('最近结束'), dense: true),
            if (recent.isEmpty) const ListTile(title: Text('暂无结束的任务')),
            for (final item in recent)
              Glass(
                margin: const EdgeInsets.only(bottom: 8),
                child: task(context, Map<String, dynamic>.from(item)),
              ),
          ],
        ],
      ),
    );
  }
}
