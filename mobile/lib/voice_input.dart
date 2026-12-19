import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'local_input.dart';

enum VoiceAction { send, stop, edit, draft }

typedef Recognition = ({String? text, VoiceAction action});

/// One pointer owns the microphone until release, cancellation or native timeout.
class VoiceInput extends StatefulWidget {
  const VoiceInput({
    super.key,
    required this.enabled,
    required this.capture,
    required this.canSend,
  });

  final bool enabled, canSend;
  final Future<void> Function(Future<Recognition> Function()) capture;

  @override
  State<VoiceInput> createState() => _VoiceInputState();
}

class _VoiceInputState extends State<VoiceInput> {
  int? pointer;
  final button = GlobalKey();
  VoiceAction action = VoiceAction.draft;
  bool direct = false;
  bool recording = false, finishing = false;
  String transcript = '';
  String preparing = '正在准备麦克风…';

  Future<Recognition> listen() async {
    localInput.setMethodCallHandler((call) async {
      if (!mounted || pointer == null) return;
      setState(() {
        if (call.method == 'preparing') preparing = call.arguments as String;
        if (call.method == 'recording') recording = true;
        if (call.method == 'partial') transcript = call.arguments as String;
      });
    });
    try {
      final (:text, :recovered) = await listenLocally();
      // Native recognition may finish before finger-up. Never submit on timeout.
      final result = (!finishing || recovered) && action != VoiceAction.stop
          ? VoiceAction.draft
          : action;
      return (
        text: mounted && result != VoiceAction.stop ? text : null,
        action: result,
      );
    } finally {
      if (mounted) {
        localInput.setMethodCallHandler(null);
        setState(() {
          pointer = null;
          finishing = recording = false;
          transcript = '';
        });
      }
    }
  }

  void start(PointerDownEvent event) {
    if (!widget.enabled || pointer != null || finishing) return;
    setState(() {
      pointer = event.pointer;
      preparing = '正在准备麦克风…';
      direct = widget.canSend;
      action = direct ? VoiceAction.send : VoiceAction.draft;
    });
    unawaited(widget.capture(listen));
  }

  VoiceAction target(Offset position) {
    final box = button.currentContext!.findRenderObject() as RenderBox;
    final local = box.globalToLocal(position);
    if (local.dy < -4) {
      return local.dx <= box.size.width / 2
          ? VoiceAction.stop
          : VoiceAction.edit;
    }
    return direct && widget.canSend ? VoiceAction.send : VoiceAction.draft;
  }

  void move(PointerMoveEvent event) {
    if (pointer != event.pointer) return;
    final next = target(event.position);
    if (next != action) setState(() => action = next);
  }

  void release(PointerEvent event) {
    if (pointer != event.pointer) return;
    setState(() {
      pointer = null;
      finishing = true;
      action = !recording || event is PointerCancelEvent
          ? VoiceAction.stop
          : target(event.position);
    });
    unawaited(
      localInput.invokeMethod<void>(
        action == VoiceAction.stop ? 'cancel' : 'finish',
      ),
    );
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
    final discard = action == VoiceAction.stop && holding;
    final label = finishing
        ? '正在整理文字…'
        : !holding
        ? '按住说话'
        : !recording
        ? preparing
        : switch (action) {
            VoiceAction.stop => '松开取消',
            VoiceAction.edit => '松开编辑',
            VoiceAction.send when widget.canSend => '松开发送',
            _ => '松开存草稿',
          };
    Widget zone(VoiceAction value, IconData icon, String text) {
      final active = action == value;
      final stop = value == VoiceAction.stop;
      return Expanded(
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 120),
          height: 36,
          decoration: BoxDecoration(
            color: active
                ? (stop ? colors.error : colors.primary)
                : colors.surface.withValues(alpha: .6),
            border: Border.all(color: colors.surface.withValues(alpha: .45)),
            borderRadius: BorderRadius.circular(18),
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(
                icon,
                size: 16,
                color: active
                    ? (stop ? colors.onError : colors.onPrimary)
                    : colors.onSurfaceVariant,
              ),
              const SizedBox(width: 4),
              Text(
                text,
                style: TextStyle(
                  fontSize: 13,
                  color: active
                      ? (stop ? colors.onError : colors.onPrimary)
                      : colors.onSurfaceVariant,
                ),
              ),
            ],
          ),
        ),
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (transcript.isNotEmpty && !discard)
          Container(
            constraints: const BoxConstraints(maxHeight: 72),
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
        if (holding) ...[
          Row(
            children: [
              zone(VoiceAction.stop, Icons.close_rounded, '上滑停止'),
              const SizedBox(width: 8),
              zone(VoiceAction.edit, Icons.edit_outlined, '上滑编辑'),
            ],
          ),
          const SizedBox(height: 6),
        ],
        GestureDetector(
          // Keep diagonal gestures on the microphone out of the horizontal pager.
          onHorizontalDragUpdate: (_) {},
          child: Listener(
            key: button,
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
                    : colors.secondaryContainer.withValues(alpha: .78),
                borderRadius: BorderRadius.circular(24),
                border: Border.all(
                  color: colors.surface.withValues(alpha: .55),
                ),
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
        ),
      ],
    );
  }
}
