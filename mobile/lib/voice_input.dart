import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'local_input.dart';

/// One pointer owns the microphone until release, cancellation or native timeout.
class VoiceInput extends StatefulWidget {
  const VoiceInput({super.key, required this.enabled, required this.capture});

  final bool enabled;
  final Future<void> Function(Future<String?> Function()) capture;

  @override
  State<VoiceInput> createState() => _VoiceInputState();
}

class _VoiceInputState extends State<VoiceInput> {
  int? pointer;
  double startY = 0;
  bool recording = false, discard = false, finishing = false;
  String transcript = '';

  Future<String?> listen() async {
    localInput.setMethodCallHandler((call) async {
      if (!mounted || pointer == null) return;
      setState(() {
        if (call.method == 'recording') recording = true;
        if (call.method == 'partial') transcript = call.arguments as String;
      });
    });
    try {
      final text = await localInput.invokeMethod<String>('listen');
      return mounted && !discard ? text : null;
    } finally {
      if (mounted) {
        localInput.setMethodCallHandler(null);
        setState(() {
          pointer = null;
          finishing = recording = discard = false;
          transcript = '';
        });
      }
    }
  }

  void start(PointerDownEvent event) {
    if (!widget.enabled || pointer != null || finishing) return;
    setState(() {
      pointer = event.pointer;
      startY = event.position.dy;
    });
    unawaited(widget.capture(listen));
  }

  void move(PointerMoveEvent event) {
    if (pointer != event.pointer) return;
    final cancel = startY - event.position.dy > 64;
    if (cancel != discard) setState(() => discard = cancel);
  }

  void release(PointerEvent event) {
    if (pointer != event.pointer) return;
    setState(() {
      pointer = null;
      finishing = true;
      discard = discard || !recording || event is PointerCancelEvent;
    });
    unawaited(localInput.invokeMethod<void>(discard ? 'cancel' : 'finish'));
  }

  @override
  void dispose() {
    if (pointer != null || finishing) {
      localInput.setMethodCallHandler(null);
      unawaited(localInput.invokeMethod<void>('cancel'));
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final holding = pointer != null;
    final label = finishing
        ? '正在整理文字…'
        : !holding
        ? '按住说话'
        : discard
        ? '松开取消'
        : recording
        ? '松开转文字 · 上滑取消'
        : '正在准备麦克风…';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (transcript.isNotEmpty && !discard)
          Container(
            constraints: const BoxConstraints(maxHeight: 104),
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
            child: SingleChildScrollView(
              reverse: true,
              primary: false,
              child: Text(
                transcript,
                style: Theme.of(context).textTheme.bodyLarge,
              ),
            ),
          ),
        Listener(
          behavior: HitTestBehavior.opaque,
          onPointerDown: start,
          onPointerMove: move,
          onPointerUp: release,
          onPointerCancel: release,
          child: Container(
            alignment: Alignment.center,
            constraints: const BoxConstraints(minHeight: 48),
            decoration: BoxDecoration(
              color: discard
                  ? colors.errorContainer
                  : holding
                  ? colors.primary
                  : colors.secondaryContainer,
              borderRadius: BorderRadius.circular(12),
            ),
            child: Text(
              label,
              style: Theme.of(context).textTheme.labelLarge?.copyWith(
                color: discard
                    ? colors.onErrorContainer
                    : holding
                    ? colors.onPrimary
                    : colors.onSecondaryContainer,
              ),
            ),
          ),
        ),
      ],
    );
  }
}
