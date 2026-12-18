import 'package:material_ui/material_ui.dart';

import 'link.dart';

Future<bool?> editKnowledge(
  BuildContext context,
  Computer pc, {
  String text = '',
}) => showDialog<bool>(
  context: context,
  builder: (_) => _KnowledgeEditor(pc, text),
);

class _KnowledgeEditor extends StatefulWidget {
  const _KnowledgeEditor(this.pc, this.text);
  final Computer pc;
  final String text;

  @override
  State<_KnowledgeEditor> createState() => _KnowledgeEditorState();
}

class _KnowledgeEditorState extends State<_KnowledgeEditor> {
  late final input = TextEditingController(text: widget.text);
  late final pin = widget.pc.target?['pin'];
  bool saving = false, failed = false;

  @override
  void dispose() {
    input.dispose();
    super.dispose();
  }

  bool get allowed =>
      pin != null &&
      pin == widget.pc.target?['pin'] &&
      widget.pc.ready &&
      widget.pc.catalog.allowed.contains('knowledge_import');

  Future<void> save() async {
    if (saving || !allowed) return;
    setState(() {
      saving = true;
      failed = false;
    });
    try {
      await widget.pc.catalog.read('knowledge_import', {
        'content': input.text.trim(),
      });
      if (mounted) Navigator.pop(context, true);
    } catch (_) {
      if (mounted) {
        setState(() {
          saving = false;
          failed = true;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: widget.pc,
    builder: (context, _) => AlertDialog(
      title: const Text('保存至知识库'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              allowed
                  ? "保存到 ${computerLabel(widget.pc.target!)} 的知识库收件箱"
                  : '连接电脑，并在「设置 → 设备互联」开启「允许保存手机笔记」。',
            ),
            TextField(
              controller: input,
              enabled: !saving,
              onChanged: (_) => setState(() {}),
              minLines: 3,
              maxLines: 8,
              maxLength: 3000,
            ),
            if (failed) const Text('保存结果未确认，可重新保存。相同内容会自动去重。'),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: saving ? null : () => Navigator.pop(context),
          child: const Text('取消'),
        ),
        FilledButton(
          onPressed:
              allowed &&
                  !saving &&
                  input.text.trim().isNotEmpty &&
                  input.text.trim().runes.length <= 3000
              ? save
              : null,
          child: const Text('保存'),
        ),
      ],
    ),
  );
}
