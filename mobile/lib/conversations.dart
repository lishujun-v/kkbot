import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'link.dart';
import 'local_input.dart';
import 'package:flutter/foundation.dart';
import 'request_card.dart';
import 'mobile_ui.dart';
import 'materials.dart';

class _ReadAloud extends StatelessWidget {
  const _ReadAloud(this.turn);
  final Turn turn;
  static final active = ValueNotifier<Turn?>(null);

  Future<void> toggle(BuildContext context) async {
    final stop = active.value == turn;
    active.value = stop ? null : turn;
    try {
      await localInput.invokeMethod<void>(
        stop ? 'stopReading' : 'speak',
        stop ? null : turn.text,
      );
    } on PlatformException catch (error) {
      if (context.mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(error.message ?? '本机朗读不可用')));
      }
    } finally {
      if (!stop && active.value == turn) active.value = null;
    }
  }

  @override
  Widget build(BuildContext context) => ValueListenableBuilder(
    valueListenable: active,
    builder: (context, current, _) => IconButton(
      tooltip: current == turn ? '停止朗读' : '朗读回复',
      onPressed: () => toggle(context),
      icon: Icon(
        current == turn ? Icons.stop_circle_outlined : Icons.volume_up_outlined,
        size: 20,
      ),
    ),
  );
}

class Reply extends StatelessWidget {
  const Reply(this.turn, {super.key});
  final Turn turn;

  @override
  Widget build(BuildContext context) {
    final style = Theme.of(context).textTheme.bodyLarge!.copyWith(height: 1.55);
    if (!turn.done) return SelectableText(turn.text, style: style);
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final box = BoxDecoration(
      color: colors.surfaceContainerHighest,
      borderRadius: BorderRadius.circular(10),
    );
    return SelectionArea(
      child: MarkdownBody(
        data: turn.text,
        styleSheet: MarkdownStyleSheet(
          p: style,
          h1: theme.textTheme.headlineSmall,
          h2: theme.textTheme.titleLarge,
          h3: theme.textTheme.titleMedium,
          h4: style,
          h5: style,
          h6: style,
          listBullet: style,
          blockquote: style,
          tableBody: style,
          tableHead: style.copyWith(fontWeight: FontWeight.bold),
          a: style.copyWith(color: colors.primary),
          code: style.copyWith(
            fontFamily: 'monospace',
            fontSize: 14,
            backgroundColor: colors.surfaceContainerHighest,
          ),
          codeblockDecoration: box,
          blockquoteDecoration: box,
        ),
        // Never fetch third-party URLs or open local files while rendering a message.
        imageBuilder: (_, _, alt) =>
            Text('〔${alt?.isNotEmpty == true ? alt : "图片"}〕'),
      ),
    );
  }
}

String stateLabel(Turn t) {
  if (t.pending.isNotEmpty) return '等待你处理';
  if (!t.done) return t.liveStatus;
  return switch (t.outcome) {
    'completed' => '已完成',
    'cancelled' => '已停止',
    'interrupted' => '已中断',
    _ => '未完成',
  };
}

class TurnView extends StatelessWidget {
  const TurnView(this.pc, this.t, {super.key, this.onReuse});
  final ValueChanged<String>? onReuse;
  final Computer pc;
  final Turn t;
  Future<void> copy(BuildContext context, String text) async {
    await Clipboard.setData(ClipboardData(text: text));
    if (context.mounted) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('已复制')));
    }
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Align(
          alignment: Alignment.centerRight,
          child: Container(
            constraints: BoxConstraints(
              maxWidth: MediaQuery.sizeOf(context).width * .82,
            ),
            child: Glass(
              color: colors.primary,
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
              child: SelectableText(
                t.prompt,
                style: TextStyle(
                  color: colors.onPrimary,
                  fontSize: 16,
                  height: 1.45,
                ),
              ),
            ),
          ),
        ),
        const SizedBox(height: 14),
        if (t.done || t.text.isNotEmpty)
          Glass(
            padding: const EdgeInsets.fromLTRB(14, 12, 14, 4),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (t.text.isNotEmpty) Reply(t),
                if (t.done && t.text.contains(']('))
                  ReplyDeliveries(pc, t, key: ValueKey(t.id)),
                if (t.done)
                  Row(
                    children: [
                      if (t.text.isNotEmpty)
                        IconButton(
                          tooltip: '复制回复',
                          onPressed: () => copy(context, t.text),
                          icon: const Icon(Icons.copy_outlined, size: 19),
                        ),
                      if (defaultTargetPlatform == TargetPlatform.iOS &&
                          t.outcome == 'completed' &&
                          t.text.isNotEmpty)
                        _ReadAloud(t),
                      PopupMenuButton<String>(
                        tooltip: '消息操作',
                        onSelected: (action) {
                          if (action == 'reuse') {
                            onReuse?.call(t.input);
                          } else {
                            copy(context, t.input);
                          }
                        },
                        itemBuilder: (_) => [
                          const PopupMenuItem(
                            value: 'copy_prompt',
                            child: Text('复制提问'),
                          ),
                          if (onReuse != null)
                            const PopupMenuItem(
                              value: 'reuse',
                              child: Text('编辑后重发'),
                            ),
                        ],
                      ),
                    ],
                  ),
              ],
            ),
          ),
        for (final req in t.pending.values)
          RequestCard(key: ValueKey(req['request_id']), pc: pc, request: req),
        const SizedBox(height: 24),
      ],
    );
  }
}

class ThreadList extends StatelessWidget {
  const ThreadList(this.pc, {super.key});
  final Computer pc;
  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: pc,
    builder: (context, _) {
      final h = pc.history;
      return SafeArea(
        child: SizedBox(
          height: MediaQuery.sizeOf(context).height * .7,
          child: Column(
            children: [
              ListTile(
                title: const Text('历史会话'),
                subtitle: Text(pc.busy ? '请先完成或停止当前任务' : '仅显示这台手机发起的会话'),
                trailing: IconButton(
                  tooltip: '刷新',
                  onPressed: h.enabled ? () => h.list() : null,
                  icon: const Icon(Icons.refresh),
                ),
              ),
              if (h.loading) const LinearProgressIndicator(),
              if (h.error != null) Text(h.error!),
              if (!h.loading && h.threads.isEmpty) const Text('暂无历史会话'),
              Expanded(
                child: ListView.builder(
                  itemCount: h.threads.length + (h.more == null ? 0 : 1),
                  itemBuilder: (context, i) {
                    if (i == h.threads.length) {
                      return TextButton(
                        onPressed: h.enabled ? () => h.list(next: true) : null,
                        child: const Text('更多会话'),
                      );
                    }
                    final row = h.threads[i];
                    final date = DateTime.parse(row['started']).toLocal();
                    return ListTile(
                      leading: const Icon(Icons.chat_bubble_outline_rounded),
                      selected: h.anchor == row['message'],
                      title: Text(
                        row['title'],
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                      subtitle: Text(
                        '${date.year} 年 ${date.month} 月 ${date.day} 日 · ${TimeOfDay.fromDateTime(date).format(context)}',
                      ),
                      onTap: !h.enabled || pc.busy
                          ? null
                          : () {
                              Navigator.pop(context, row['message']);
                            },
                    );
                  },
                ),
              ),
            ],
          ),
        ),
      );
    },
  );
}

class TaskList extends StatelessWidget {
  const TaskList(this.pc, this.chat, {super.key, this.history, this.live});
  final Computer pc;
  final VoidCallback chat;
  final VoidCallback? history, live;
  @override
  Widget build(BuildContext context) {
    final latest = pc.latest;
    final active = latest != null && !latest.done ? latest : null;
    final recent = pc.turns.length - (active == null ? 0 : 1);
    final colors = Theme.of(context).colorScheme;
    return CustomScrollView(
      slivers: [
        SliverPadding(
          padding: const EdgeInsets.fromLTRB(20, 6, 20, 4),
          sliver: SliverList.list(
            children: [
              if (active != null)
                Glass(
                  margin: EdgeInsets.zero,
                  color: active.pending.isEmpty
                      ? colors.surface
                      : colors.tertiaryContainer,
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(
                          active.prompt,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: Theme.of(context).textTheme.titleMedium,
                        ),
                        const SizedBox(height: 6),
                        Align(
                          alignment: Alignment.centerLeft,
                          child: StatusLabel(
                            stateLabel(active),
                            attention: active.pending.isNotEmpty,
                          ),
                        ),
                        if (live != null)
                          TextButton.icon(
                            onPressed: live,
                            icon: const Icon(Icons.lock_clock_outlined),
                            label: const Text('在锁屏显示当前任务'),
                          ),
                        if (active.pending.isNotEmpty)
                          OutlinedButton(
                            onPressed: chat,
                            child: const Text('查看请求'),
                          ),
                      ],
                    ),
                  ),
                ),
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('近期执行'),
                trailing: pc.history.supported
                    ? TextButton.icon(
                        onPressed: history,
                        icon: const Icon(Icons.history_rounded),
                        label: const Text('历史会话'),
                      )
                    : null,
              ),
              if (recent == 0) const Text('本会话暂无已结束的任务'),
            ],
          ),
        ),
        SliverPadding(
          padding: const EdgeInsets.symmetric(horizontal: 20),
          sliver: SliverList.builder(
            itemCount: recent,
            itemBuilder: (context, index) {
              final turn = pc.turns[recent - index - 1];
              return Glass(
                margin: const EdgeInsets.only(bottom: 8),
                padding: const EdgeInsets.symmetric(horizontal: 12),
                child: ExpansionTile(
                  key: PageStorageKey(turn.id),
                  tilePadding: EdgeInsets.zero,
                  title: Text(
                    turn.prompt,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                  subtitle: Align(
                    alignment: Alignment.centerLeft,
                    child: StatusLabel(
                      stateLabel(turn),
                      error: turn.outcome == 'failed',
                    ),
                  ),
                  leading: Icon(
                    turn.outcome == 'completed'
                        ? Icons.check_rounded
                        : Icons.info_outline,
                  ),
                  children: [if (turn.text.isNotEmpty) Reply(turn)],
                ),
              );
            },
          ),
        ),
        SliverPadding(
          padding: const EdgeInsets.fromLTRB(20, 8, 20, 16),
          sliver: SliverList.list(
            children: [
              if (pc.history.earlier != null) Earlier(pc),
              OutlinedButton(onPressed: chat, child: const Text('返回当前对话')),
            ],
          ),
        ),
      ],
    );
  }
}

class Earlier extends StatelessWidget {
  const Earlier(this.pc, {super.key});
  final Computer pc;
  @override
  Widget build(BuildContext context) => TextButton(
    onPressed: pc.history.enabled && pc.history.anchor != null
        ? () => pc.history.open(pc.history.anchor!, older: true)
        : null,
    child: const Text('加载更早的消息'),
  );
}
