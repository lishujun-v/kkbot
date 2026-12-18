import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';
import 'package:material_ui/material_ui.dart';

const localInput = MethodChannel('kkbot/local_input');

/// Preserve the original draft when the combined text exceeds the gateway limit.
bool insertRecognition(TextEditingController input, String text) {
  final value = input.value;
  final selection = value.selection;
  final start = selection.isValid ? selection.start : value.text.length;
  final end = selection.isValid ? selection.end : start;
  final draft = value.text.replaceRange(start, end, text);
  if (draft.runes.length > 8000) return false;
  input.value = TextEditingValue(
    text: draft,
    selection: TextSelection.collapsed(offset: start + text.length),
  );
  return true;
}

Future<String?> recognize(BuildContext context, {String? hint}) async {
  final choice = await showModalBottomSheet<String>(
    context: context,
    showDragHandle: true,
    builder: (ctx) => SafeArea(
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            for (final (id, icon, label) in [
              ('speech', Icons.mic_none_rounded, '语音输入'),
              ('camera', Icons.camera_alt_outlined, '拍照提取文字'),
              ('gallery', Icons.photo_outlined, '从相册提取文字'),
            ])
              if (hint == null ||
                  (hint == 'voice' ? id == 'speech' : id != 'speech'))
                ListTile(
                  leading: Icon(icon),
                  title: Text(label),
                  onTap: () => Navigator.pop(ctx, id),
                ),
            const Padding(
              padding: EdgeInsets.all(16),
              child: Text('仅在本机识别，文字将插入草稿'),
            ),
          ],
        ),
      ),
    ),
  );
  if (choice == null || !context.mounted) return null;
  if (choice == 'speech') {
    return showModalBottomSheet<String>(
      context: context,
      isDismissible: false,
      enableDrag: false,
      builder: (_) => const DictationSheet(),
    );
  }
  final photo = await ImagePicker().pickImage(
    source: choice == 'camera' ? ImageSource.camera : ImageSource.gallery,
    maxWidth: 3072,
    maxHeight: 3072,
    requestFullMetadata: false,
  );
  if (photo == null) return null;
  return localInput.invokeMethod<String>('read', photo.path);
}

class DictationSheet extends StatefulWidget {
  const DictationSheet({super.key});
  @override
  State<DictationSheet> createState() => _DictationState();
}

class _DictationState extends State<DictationSheet> {
  String transcript = '';
  String? error;
  bool recording = false, finishing = false, closing = false;

  @override
  void initState() {
    super.initState();
    localInput.setMethodCallHandler((call) async {
      if (!mounted || closing) return;
      setState(() {
        if (call.method == 'recording') recording = true;
        if (call.method == 'partial') transcript = call.arguments as String;
      });
    });
    listen();
  }

  Future<void> listen() async {
    try {
      final text = await localInput.invokeMethod<String>('listen');
      if (mounted && !closing) {
        closing = true;
        Navigator.pop(context, text);
      }
    } on PlatformException catch (e) {
      if (mounted) setState(() => error = e.message ?? '请使用键盘输入');
    } catch (_) {
      if (mounted) setState(() => error = '语音输入暂不可用');
    }
  }

  void cancel() {
    closing = true;
    localInput.invokeMethod<void>('cancel');
    Navigator.pop(context);
  }

  @override
  void dispose() {
    localInput.setMethodCallHandler(null);
    if (!closing) localInput.invokeMethod<void>('cancel');
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => SafeArea(
    child: SingleChildScrollView(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              error ??
                  (finishing
                      ? '正在整理文字…'
                      : recording
                      ? '正在听 · 普通话'
                      : '正在准备本机识别…'),
            ),
            const SizedBox(height: 16),
            if (error == null)
              Text(transcript, maxLines: 5, overflow: TextOverflow.ellipsis),
            const SizedBox(height: 16),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceEvenly,
              children: [
                TextButton(
                  onPressed: cancel,
                  child: Text(error == null ? '取消' : '关闭'),
                ),
                if (error == null)
                  FilledButton(
                    onPressed: recording && !finishing
                        ? () {
                            setState(() => finishing = true);
                            localInput.invokeMethod<void>('finish');
                          }
                        : null,
                    child: const Text('完成'),
                  ),
              ],
            ),
          ],
        ),
      ),
    ),
  );
}
