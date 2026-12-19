import 'composer_sheet.dart';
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
  Widget build(BuildContext context) {
    final showModels =
        models && widget.pc.catalog.allowed.contains('run_options');
    final showWorkspace =
        workspaces && widget.pc.catalog.allowed.contains('workspaces');
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Row(
          children: [
            const SizedBox(width: 8),
            Expanded(
              child: Text(switch (execution) {
                ExecutionMode.safe => '安全 · 在沙箱内执行',
                ExecutionMode.ask => '授权 · 需要时暂停并询问',
                ExecutionMode.auto => '自动 · 按电脑授权执行',
              }, style: Theme.of(context).textTheme.bodySmall),
            ),
            TextButton(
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
        ComposerRow([
          for (final (value, icon) in const [
            (ExecutionMode.safe, Icons.shield_outlined),
            (ExecutionMode.ask, Icons.lock_outline),
            (ExecutionMode.auto, Icons.bolt_outlined),
          ])
            ComposerButton(
              icon,
              value.label,
              widget.pc.ready && widget.pc.allowsMode(value)
                  ? () => setState(() => execution = value)
                  : null,
              selected: execution == value && widget.pc.allowsMode(value),
              hint: widget.pc.allowsMode(value) ? null : '请在电脑的「设置 → 设备互联」中授权',
            ),
        ]),
        if (showModels || showWorkspace)
          FutureBuilder<Data>(
            future: showModels ? options : null,
            builder: (context, state) {
              final data = showModels ? state.data : null;
              final rows = List<Data>.from(data?['models'] as List? ?? []);
              final selected = rows.any((row) => row['id'] == model)
                  ? model
                  : null;
              final modes = data?['modes'] as List? ?? [];
              return ComposerRow([
                if (showModels) ...[
                  ComposerButton(
                    Icons.memory_outlined,
                    state.hasError
                        ? '读取失败'
                        : model == null
                        ? '模型'
                        : selected == null
                        ? '不可用'
                        : name ?? selected,
                    data == null
                        ? null
                        : () async {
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
                    hint: state.hasError
                        ? '无法读取模型列表，请重新打开'
                        : name ?? '模型 · 电脑默认',
                  ),
                  MenuAnchor(
                    menuChildren: [
                      for (final (id, label) in [
                        ('general', '通用'),
                        ('research', '调研'),
                        ('code', '代码'),
                      ])
                        if (modes.contains(id))
                          MenuItemButton(
                            onPressed: () => setState(
                              () => mode = id == 'general' ? null : id,
                            ),
                            child: Text(label),
                          ),
                    ],
                    builder: (_, controller, _) => ComposerButton(
                      Icons.tune,
                      ComposerOptions(mode: mode).modeLabel,
                      modes.isEmpty ? null : () => controller.open(),
                      hint: '工作模式',
                    ),
                  ),
                ],
                if (showWorkspace)
                  ComposerButton(
                    Icons.folder_open,
                    workspace?.lastOrNull ?? '工作空间',
                    () async {
                      final path = await showDialog<List<String>>(
                        context: context,
                        builder: (_) => _WorkspacePicker(widget.pc),
                      );
                      if (mounted && path != null) {
                        setState(() => workspace = path.isEmpty ? null : path);
                      }
                    },
                    hint: workspace?.join('/') ?? '默认工作目录',
                  ),
              ]);
            },
          ),
      ],
    );
  }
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
