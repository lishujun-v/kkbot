import 'package:material_ui/material_ui.dart';

import 'link.dart';

class ComposerOptions {
  const ComposerOptions({
    this.model,
    this.modelName,
    this.mode,
    this.workspace,
  });
  final String? model, modelName, mode;
  final List<String>? workspace;

  String get modeLabel => switch (mode) {
    'research' => '调研',
    'code' => '代码',
    _ => '通用',
  };
}

typedef SendSettings = ({ComposerOptions options, ExecutionMode execution});

class ComposerSettings extends StatefulWidget {
  const ComposerSettings(this.pc, this.initial, {super.key});
  final Computer pc;
  final ComposerOptions initial;

  @override
  State<ComposerSettings> createState() => _ComposerSettingsState();
}

class _ComposerSettingsState extends State<ComposerSettings> {
  late final bool models = widget.pc.catalog.allowed.contains('run_options');
  late final bool workspaces = widget.pc.catalog.allowed.contains('workspaces');
  late final Future<Data>? options = models
      ? widget.pc.catalog.read('run_options', {})
      : null;
  late ExecutionMode execution = widget.pc.nextMode;
  late String? model = models ? widget.initial.model : null;
  late String? name = models ? widget.initial.modelName : null;
  late String? mode = models ? widget.initial.mode : null;
  late List<String>? workspace = workspaces ? widget.initial.workspace : null;

  @override
  Widget build(BuildContext context) => SafeArea(
    child: Padding(
      padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
      child: ListView(
        shrinkWrap: true,
        children: [
          const ListTile(title: Text('发送设置'), subtitle: Text('执行方式在当前会话内持续生效')),
          for (final (value, icon, caption) in const [
            (ExecutionMode.safe, Icons.shield_outlined, '在沙箱内执行'),
            (ExecutionMode.ask, Icons.lock_outline, '需要授权时暂停并询问'),
            (ExecutionMode.auto, Icons.bolt_outlined, '按电脑授权自动执行'),
          ])
            ListTile(
              leading: Icon(icon),
              title: Text(value.label),
              subtitle: Text(
                widget.pc.allowsMode(value) ? caption : '请在电脑的「设置 → 设备互联」中授权',
              ),
              enabled: widget.pc.ready && widget.pc.allowsMode(value),
              trailing: execution == value && widget.pc.allowsMode(value)
                  ? const Icon(Icons.check)
                  : null,
              onTap: () => setState(() => execution = value),
            ),
          if (models || workspaces) const Divider(),
          if (models && widget.pc.catalog.allowed.contains('run_options'))
            FutureBuilder<Data>(
              future: options,
              builder: (context, state) {
                if (state.hasError) {
                  return const ListTile(title: Text('无法读取模型列表，请重新打开'));
                }
                final data = state.data;
                if (data == null) return const LinearProgressIndicator();
                final rows = List<Data>.from(data['models'] as List);
                final selected = rows.any((row) => row['id'] == model)
                    ? model
                    : null;
                return Column(
                  children: [
                    ListTile(
                      leading: const Icon(Icons.memory_outlined),
                      title: const Text('模型'),
                      subtitle: Text(
                        selected == null
                            ? model == null
                                  ? '电脑默认'
                                  : '所选模型已不可用'
                            : name ?? selected,
                      ),
                      onTap: () async {
                        final choice = await showDialog<String>(
                          context: context,
                          builder: (context) => SimpleDialog(
                            title: const Text('选择模型'),
                            children: [
                              SimpleDialogOption(
                                onPressed: () => Navigator.pop(context, ''),
                                child: const Text('电脑默认'),
                              ),
                              for (final row in rows)
                                SimpleDialogOption(
                                  onPressed: () =>
                                      Navigator.pop(context, row['id']),
                                  child: Text(
                                    "${row['name']} · ${row['provider']}",
                                  ),
                                ),
                            ],
                          ),
                        );
                        if (mounted && choice != null) {
                          setState(() {
                            model = choice.isEmpty ? null : choice;
                            name = rows
                                .where((row) => row['id'] == choice)
                                .firstOrNull?['name'];
                          });
                        }
                      },
                    ),
                    ListTile(
                      leading: const Icon(Icons.tune),
                      title: const Text('工作模式'),
                      trailing: DropdownButton<String>(
                        value:
                            (data['modes'] as List).contains(mode ?? 'general')
                            ? mode ?? 'general'
                            : null,
                        items: [
                          for (final (id, label) in [
                            ('general', '通用'),
                            ('research', '调研'),
                            ('code', '代码'),
                          ])
                            if ((data['modes'] as List).contains(id))
                              DropdownMenuItem(value: id, child: Text(label)),
                        ],
                        onChanged: (value) => setState(
                          () => mode = value == 'general' ? null : value,
                        ),
                      ),
                    ),
                  ],
                );
              },
            ),
          if (workspaces && widget.pc.catalog.allowed.contains('workspaces'))
            ListTile(
              leading: const Icon(Icons.folder_open),
              title: const Text('工作空间'),
              subtitle: Text(workspace?.join('/') ?? '默认工作目录'),
              onTap: () async {
                final path = await showDialog<List<String>>(
                  context: context,
                  builder: (_) => _WorkspacePicker(widget.pc),
                );
                if (mounted && path != null) {
                  setState(() => workspace = path.isEmpty ? null : path);
                }
              },
            ),
          FilledButton(
            onPressed: !widget.pc.ready
                ? null
                : () => Navigator.pop(context, (
                    options: ComposerOptions(
                      model: model,
                      modelName: name,
                      mode: mode,
                      workspace: workspace,
                    ),
                    execution: execution,
                  )),
            child: const Text('完成'),
          ),
        ],
      ),
    ),
  );
}

class _WorkspacePicker extends StatefulWidget {
  const _WorkspacePicker(this.pc);
  final Computer pc;

  @override
  State<_WorkspacePicker> createState() => _WorkspacePickerState();
}

class _WorkspacePickerState extends State<_WorkspacePicker> {
  List<String> parts = [];
  final folders = <Data>[];
  String? after;
  bool busy = true, error = false;

  @override
  void initState() {
    super.initState();
    load([], null);
  }

  Future<void> load(List<String> path, String? cursor) async {
    setState(() {
      busy = true;
      error = false;
    });
    try {
      final data = await widget.pc.catalog.read('workspaces', {
        'parts': path,
        'after': ?cursor,
      });
      if (!mounted) return;
      setState(() {
        if (cursor == null) folders.clear();
        parts = path;
        folders.addAll(List<Data>.from(data['items'] as List));
        after = data['after'];
      });
    } catch (_) {
      if (mounted) setState(() => error = true);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('选择工作目录'),
    content: SizedBox(
      width: 320,
      height: MediaQuery.sizeOf(context).height * .35,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(parts.isEmpty ? '默认工作目录' : parts.join('/')),
          if (busy) const LinearProgressIndicator(),
          if (error) const Text('无法读取目录，请重试'),
          if (parts.isNotEmpty)
            TextButton.icon(
              onPressed: busy
                  ? null
                  : () => load(parts.sublist(0, parts.length - 1), null),
              icon: const Icon(Icons.arrow_upward),
              label: const Text('上一级'),
            ),
          Expanded(
            child: ListView(
              children: [
                for (final folder in folders)
                  ListTile(
                    leading: const Icon(Icons.folder_outlined),
                    title: Text(folder['name']),
                    onTap: busy || parts.length >= 16
                        ? null
                        : () =>
                              load([...parts, folder['name'] as String], null),
                  ),
                if (after != null)
                  TextButton(
                    onPressed: busy ? null : () => load(parts, after),
                    child: const Text('加载更多'),
                  ),
                if (!busy && error && folders.isEmpty)
                  TextButton(
                    onPressed: () => load(parts, null),
                    child: const Text('重试'),
                  ),
              ],
            ),
          ),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('取消'),
      ),
      FilledButton(
        onPressed: busy ? null : () => Navigator.pop(context, parts),
        child: const Text('使用此目录'),
      ),
    ],
  );
}
