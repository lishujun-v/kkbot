import 'mobile_ui.dart';
import 'package:material_ui/material_ui.dart';
import 'link.dart';
import 'local_input.dart';
import 'package:flutter/services.dart';
import 'package:flutter/foundation.dart';

class RequestCard extends StatefulWidget {
  const RequestCard({super.key, required this.pc, required this.request});
  final Computer pc;
  final Data request;

  @override
  State<RequestCard> createState() => _RequestCardState();
}

class _RequestCardState extends State<RequestCard> {
  final answer = TextEditingController();
  final choices = <String>{};
  bool recognizing = false;

  Future<void> capture(String? hint) async {
    setState(() => recognizing = true);
    try {
      final result = await recognize(context, hint: hint);
      if (!mounted || result == null || result.trim().isEmpty) return;
      if (answer.text.runes.length + result.runes.length + 1 > 4000) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(const SnackBar(content: Text('识别结果超过回答长度，请缩小识别范围')));
        return;
      }
      final draft = answer.text.isEmpty
          ? result.trim()
          : '${answer.text}\n${result.trim()}';
      answer.value = TextEditingValue(
        text: draft,
        selection: TextSelection.collapsed(offset: draft.length),
      );
    } on PlatformException {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(const SnackBar(content: Text('无法读取识别结果')));
      }
    } finally {
      if (mounted) setState(() => recognizing = false);
    }
  }

  @override
  void dispose() {
    answer.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final pc = widget.pc;
    final req = widget.request;
    final id = req['request_id'];
    final busy = pc.latest!.sending.contains(id);
    final enabled = pc.ready && !busy && !recognizing;
    final approval = req['type'] == 'approval_request';
    final multi = req['question_type'] == 'multiple_choice';
    final text = req['question_type'] == 'text';
    final ios = defaultTargetPlatform == TargetPlatform.iOS;
    final hint = switch (req['input_hint']) {
      'photo_ocr' => 'photo_ocr',
      'voice' => 'voice',
      _ => null,
    };
    final theme = Theme.of(context);
    final valid = text ? answer.text.trim().isNotEmpty : choices.isNotEmpty;
    return Glass(
      margin: const EdgeInsets.symmetric(vertical: 12),
      color: approval ? theme.colorScheme.tertiaryContainer : null,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              approval ? '请求执行命令' : '需要你补充信息',
              style: theme.textTheme.titleMedium,
            ),
            const SizedBox(height: 10),
            if (approval) ...[
              if (!pc.canApprove || req['command'] is! String)
                const Text('请在电脑端处理此请求')
              else ...[
                if ((req['justification'] ?? '') != '')
                  Text(req['justification']),
                SelectableText('目录：${req['workdir']}'),
                const SizedBox(height: 10),
                SelectableText(
                  req['command'],
                  style: const TextStyle(fontFamily: 'monospace'),
                ),
                const SizedBox(height: 12),
                Wrap(
                  alignment: WrapAlignment.end,
                  spacing: 12,
                  children: [
                    OutlinedButton(
                      onPressed: enabled ? () => pc.respond(req, false) : null,
                      child: const Text('拒绝'),
                    ),
                    FilledButton(
                      onPressed: enabled && !pc.auth.busy
                          ? () async {
                              final error = await pc.respond(req, true);
                              if (context.mounted && error != null) {
                                ScaffoldMessenger.of(
                                  context,
                                ).showSnackBar(SnackBar(content: Text(error)));
                              }
                            }
                          : null,
                      child: Text(pc.auth.enabled ? '验证并允许一次' : '允许一次'),
                    ),
                  ],
                ),
              ],
            ] else ...[
              SelectableText(req['question']),
              if (text)
                TextField(
                  controller: answer,
                  enabled: enabled,
                  minLines: 1,
                  maxLines: 5,
                  maxLength: 4000,
                  onChanged: (_) => setState(() {}),
                  decoration: InputDecoration(
                    hintText: req['placeholder'] ?? '输入回答',
                    suffixIcon: ios
                        ? IconButton(
                            tooltip: '本机识别文字',
                            icon: Icon(
                              hint == 'photo_ocr'
                                  ? Icons.document_scanner_outlined
                                  : Icons.mic_none_rounded,
                            ),
                            onPressed: enabled ? () => capture(hint) : null,
                          )
                        : null,
                  ),
                )
              else
                for (final String option in req['options'] ?? [])
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    enabled: enabled,
                    leading: Icon(
                      choices.contains(option)
                          ? (multi
                                ? Icons.check_box
                                : Icons.radio_button_checked)
                          : (multi
                                ? Icons.check_box_outline_blank
                                : Icons.radio_button_unchecked),
                    ),
                    title: Text(option),
                    onTap: () => setState(() {
                      if (!multi) choices.clear();
                      if (!choices.add(option)) choices.remove(option);
                    }),
                  ),
              if (text && hint != null) ...[
                if (ios)
                  Text(
                    hint == 'photo_ocr'
                        ? '可拍照或从相册提取文字，检查后提交。'
                        : '可语音转文字，检查后提交。',
                  ),
                TextButton(
                  onPressed: enabled
                      ? () => pc.respond(req, '用户选择跳过本次输入请求。')
                      : null,
                  child: const Text('跳过此次输入'),
                ),
              ],
              FilledButton(
                onPressed: !enabled || !valid
                    ? null
                    : () => pc.respond(
                        req,
                        text
                            ? answer.text.trim()
                            : multi
                            ? choices.toList()
                            : choices.first,
                      ),
                child: const Text('提交回答'),
              ),
            ],
            if (busy) const Text('等待电脑确认…'),
            if (pc.latest!.errors.contains(id))
              Text(
                '提交无效或请求已失效，请检查后重试',
                style: TextStyle(color: theme.colorScheme.error),
              ),
          ],
        ),
      ),
    );
  }
}
