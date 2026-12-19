import 'mobile_ui.dart';
import 'package:material_ui/material_ui.dart';

import 'link.dart';

class Schedules extends StatefulWidget {
  const Schedules(this.pc, {super.key});

  final Computer pc;

  @override
  State<Schedules> createState() => _SchedulesState();
}

String _timeLabel(BuildContext context, DateTime date) {
  final formats = MaterialLocalizations.of(context);
  return '${formats.formatShortDate(date)} '
      '${formats.formatTimeOfDay(TimeOfDay.fromDateTime(date))}';
}

DateTime? _date(Object? value) {
  if (value is! num || !value.isFinite || value < 0 || value > 4102444800) {
    return null;
  }
  return DateTime.fromMillisecondsSinceEpoch((value * 1000).round());
}

class _SchedulesState extends State<Schedules> {
  final items = <Data>[];
  String? after;
  bool busy = false;
  bool loaded = false;
  String? error;

  @override
  void initState() {
    super.initState();
    load();
  }

  Future<Data> request(String action, [Data fields = const {}]) =>
      widget.pc.catalog.read('schedules', {'action': action, ...fields});

  Future<void> _page({bool more = false}) async {
    final reply = await request('list', {'after': more ? after : ''});
    if (!mounted) return;
    final page = (reply['items'] as List).cast<Data>();
    setState(() {
      if (!more) items.clear();
      items.addAll(page);
      after = reply['after'] as String?;
      loaded = true;
    });
  }

  Future<void> _operation(
    Future<void> Function() action, {
    String failure = '无法读取定时任务，请刷新重试',
  }) async {
    if (busy || !mounted) return;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await action();
    } catch (_) {
      if (mounted) setState(() => error = failure);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> load({bool more = false}) => _operation(() => _page(more: more));

  Future<void> _change(String action, Data fields) => _operation(() async {
    final reply = await request(action, fields);
    if (!mounted) return;
    final message = switch (reply['status']) {
      'future_time_required' => '请先设置一个将来的执行时间',
      'invalid_interval' => '重复间隔至少为 60 秒',
      'active' => '该任务已在排队或执行中',
      'dispatch_failed' => '任务启动失败，请在电脑上查看原因',
      'ok' => null,
      _ => '操作未完成，请刷新后查看',
    };
    setState(() => error = message);
    await _page();
  }, failure: '未收到更新，请刷新确认任务状态后再操作');

  Future<void> _edit([Data? item]) async {
    Data? job;
    if (item != null) {
      await _operation(() async {
        job = (await request('detail', {'job': item['id']}))['item'] as Data;
      });
      if (job == null) return;
    }
    if (!mounted) return;
    final fields = await Navigator.push<Data>(
      context,
      MaterialPageRoute(builder: (_) => _ScheduleEditor(job)),
    );
    if (fields != null && mounted) {
      await _change(item == null ? 'create' : 'update', {
        ...fields,
        if (item != null) 'job': item['id'],
      });
    }
  }

  Future<void> _choose(String action, Data item) async {
    if (action == 'edit') return _edit(item);
    if (action == 'enable') {
      return _change(action, {
        'job': item['id'],
        'enabled': item['enabled'] != 1,
      });
    }
    final deleting = action == 'delete';
    final approved = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(deleting ? '删除定时任务？' : '立即执行任务？'),
        content: Text(deleting ? '删除计划会取消后续调度，已启动的执行会继续。' : '电脑将立即执行一次任务。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: Text(deleting ? '删除' : '执行'),
          ),
        ],
      ),
    );
    if (mounted && approved == true) await _change(action, {'job': item['id']});
  }

  Widget _tile(Data item) {
    final enabled = item['enabled'] == 1;
    final active = item['active'] == true;
    final when = _date(item['next_at']);
    final last = switch (item['last_result']) {
      'response' => '上次已完成',
      'error' => '上次执行失败',
      'cancelled' => '上次已停止',
      'interrupted' => '上次已中断',
      _ => null,
    };
    final timing = enabled && when != null
        ? '下次 ${_timeLabel(context, when)}'
        : null;
    final interval = item['interval_seconds'];
    final status = [
      if (active) '排队或执行中',
      if (!enabled) '未启用',
      ?timing,
      if (interval == null) '单次' else '每 $interval 秒',
      ?last,
    ].join(' · ');
    return ListTile(
      onTap: busy ? null : () => _edit(item),
      title: Text(
        item['prompt'] as String,
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
      ),
      subtitle: status.isEmpty ? null : Text(status),
      trailing: PopupMenuButton<String>(
        enabled: !busy,
        onSelected: (action) => _choose(action, item),
        itemBuilder: (context) => [
          const PopupMenuItem(value: 'edit', child: Text('查看与编辑')),
          PopupMenuItem(value: 'enable', child: Text(enabled ? '暂停' : '启用')),
          PopupMenuItem(
            value: 'run',
            enabled: !active,
            child: const Text('立即执行'),
          ),
          const PopupMenuItem(value: 'delete', child: Text('删除')),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) => Column(
    children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 12, 4),
        child: Row(
          children: [
            Expanded(child: Text(loaded ? '已加载 ${items.length} 个定时任务' : '')),

            IconButton(
              tooltip: '刷新',
              onPressed: busy ? null : load,
              icon: const Icon(Icons.refresh),
            ),
            FilledButton.tonalIcon(
              onPressed: busy ? null : _edit,
              icon: const Icon(Icons.add),
              label: const Text('新建'),
            ),
          ],
        ),
      ),
      if (busy) const LinearProgressIndicator(),
      if (error != null)
        Padding(
          padding: const EdgeInsets.all(12),
          child: Text(
            error!,
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        ),
      Expanded(
        child: RefreshIndicator(
          onRefresh: load,
          child: ListView.builder(
            physics: const AlwaysScrollableScrollPhysics(),
            itemCount: items.isEmpty
                ? 1
                : items.length + (after == null ? 0 : 1),
            itemBuilder: (context, index) {
              if (index < items.length) {
                return Glass(
                  margin: const EdgeInsets.symmetric(
                    horizontal: 16,
                    vertical: 4,
                  ),
                  child: _tile(items[index]),
                );
              }
              if (items.isEmpty) {
                return ListTile(title: Text(loaded ? '暂无定时任务' : '等待获取定时任务'));
              }
              return Center(
                child: TextButton(
                  onPressed: busy ? null : () => load(more: true),
                  child: const Text('加载更多'),
                ),
              );
            },
          ),
        ),
      ),
    ],
  );
}

class _ScheduleEditor extends StatefulWidget {
  const _ScheduleEditor(this.job);
  final Data? job;

  @override
  State<_ScheduleEditor> createState() => _ScheduleEditorState();
}

class _ScheduleEditorState extends State<_ScheduleEditor> {
  final form = GlobalKey<FormState>();
  late final prompt = TextEditingController(
    text: widget.job?['prompt'] as String?,
  );
  late final interval = TextEditingController(
    text: widget.job?['interval_seconds']?.toString(),
  );
  late DateTime when =
      _date(widget.job?['next_at']) ??
      DateTime.now().add(const Duration(minutes: 10));
  String? error;

  @override
  void dispose() {
    prompt.dispose();
    interval.dispose();
    super.dispose();
  }

  Future<void> _pickTime() async {
    final now = DateTime.now();
    final lastDate = DateTime(2099, 12, 31);
    final date = await showDatePicker(
      context: context,
      initialDate: when.isBefore(now) || when.isAfter(lastDate) ? now : when,
      firstDate: now,
      lastDate: lastDate,
    );
    if (date == null || !mounted) return;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay.fromDateTime(when),
    );
    if (time == null || !mounted) return;
    setState(() {
      when = DateTime(date.year, date.month, date.day, time.hour, time.minute);
      error = null;
    });
  }

  void _save() {
    if (!form.currentState!.validate()) return;
    if (!when.isAfter(DateTime.now())) {
      setState(() => error = '请选择将来的时间');
      return;
    }
    Navigator.pop(context, {
      'prompt': prompt.text.trim(),
      'next_at': when.millisecondsSinceEpoch / 1000,
      'interval_seconds': double.tryParse(interval.text.trim()),
    });
  }

  @override
  Widget build(BuildContext context) => GlassScaffold(
    appBar: AppBar(title: Text(widget.job == null ? '新建定时任务' : '编辑定时任务')),
    body: SafeArea(
      child: Column(
        children: [
          Expanded(
            child: Form(
              key: form,
              child: SingleChildScrollView(
                padding: const EdgeInsets.all(20),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  spacing: 12,
                  children: [
                    TextFormField(
                      controller: prompt,
                      decoration: const InputDecoration(labelText: '任务内容'),
                      minLines: 2,
                      maxLines: 6,
                      maxLength: 8192,
                      validator: (value) =>
                          value == null || value.trim().isEmpty
                          ? '请填写任务内容'
                          : null,
                    ),
                    OutlinedButton.icon(
                      onPressed: _pickTime,
                      icon: const Icon(Icons.event),
                      label: Text(_timeLabel(context, when)),
                    ),
                    if (error != null)
                      Text(
                        error!,
                        style: TextStyle(
                          color: Theme.of(context).colorScheme.error,
                        ),
                      ),
                    TextFormField(
                      controller: interval,
                      decoration: const InputDecoration(
                        labelText: '重复间隔（秒）',
                        helperText: '留空为单次执行',
                      ),
                      keyboardType: const TextInputType.numberWithOptions(
                        decimal: true,
                      ),
                      validator: (value) {
                        final text = value?.trim() ?? '';
                        if (text.isEmpty) return null;
                        final seconds = double.tryParse(text);
                        return seconds == null ||
                                !seconds.isFinite ||
                                seconds < 60
                            ? '请输入至少 60 秒的间隔'
                            : null;
                      },
                    ),
                  ],
                ),
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 4, 20, 10),
            child: SizedBox(
              width: double.infinity,
              child: FilledButton(onPressed: _save, child: const Text('保存任务')),
            ),
          ),
        ],
      ),
    ),
  );
}
