import 'appearance_settings.dart';
import 'package:material_ui/material_ui.dart';
import 'link.dart';
import 'mobile_ui.dart';
import 'task_alerts.dart';
import 'package:flutter/foundation.dart'
    show defaultTargetPlatform, TargetPlatform;

class ComputerList extends StatelessWidget {
  const ComputerList(
    this.pc, {
    required this.scan,
    required this.select,
    required this.forget,
    super.key,
  });
  final Computer pc;
  final VoidCallback? scan, forget;
  final void Function(String)? select;

  void openDetails(BuildContext context, {bool preferences = false}) {
    final pin = pc.target?['pin'];
    Navigator.push<void>(
      context,
      MaterialPageRoute(
        builder: (_) => ListenableBuilder(
          listenable: pc,
          builder: (_, _) {
            if (pc.target?['pin'] != pin) {
              return GlassScaffold(
                appBar: AppBar(title: const Text('设备详情')),
                body: const Center(child: Text('当前电脑已切换')),
              );
            }
            return _DeviceDetails(pc, forget: forget, preferences: preferences);
          },
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final current = pc.target!['pin'];
    final colors = Theme.of(context).colorScheme;
    return ListView(
      padding: const EdgeInsets.fromLTRB(20, 12, 20, 16),
      children: [
        Glass(
          margin: EdgeInsets.zero,
          color: colors.secondaryContainer,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(10, 6, 10, 10),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                ListTile(
                  leading: const Icon(Icons.laptop_outlined),
                  title: Text(computerLabel(pc.target!)),
                  subtitle: Text(pc.status),
                ),
                OutlinedButton(
                  onPressed: () => openDetails(context),
                  child: const Text('设备详情'),
                ),
              ],
            ),
          ),
        ),
        const ListTile(contentPadding: EdgeInsets.zero, title: Text('已配对电脑')),
        Glass(
          child: Column(
            children: [
              for (final entry in pc.computers.entries)
                if (entry.key != current)
                  ListTile(
                    leading: const Icon(Icons.laptop_outlined),
                    title: Text(entry.value),
                    subtitle: Text('指纹 ${entry.key.substring(0, 12)}'),
                    trailing: const Icon(Icons.swap_horiz),
                    onTap: select == null ? null : () => select!(entry.key),
                  ),
              ListTile(
                leading: const Icon(Icons.qr_code_scanner),
                title: const Text('添加电脑'),
                subtitle: const Text('扫描 KKBot 设备二维码'),
                onTap: scan,
              ),
            ],
          ),
        ),
        const ListTile(contentPadding: EdgeInsets.zero, title: Text('此设备设置')),
        Glass(
          child: Column(
            children: [
              const AppearanceSettings(),
              ListTile(
                leading: const Icon(Icons.shield_outlined),
                title: const Text('设备权限'),
                trailing: const Icon(Icons.chevron_right),
                onTap: () => openDetails(context),
              ),
              if (defaultTargetPlatform == TargetPlatform.iOS)
                ListTile(
                  leading: const Icon(Icons.notifications_outlined),
                  title: const Text('通知与身份验证'),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () => openDetails(context, preferences: true),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

class _DeviceDetails extends StatelessWidget {
  const _DeviceDetails(
    this.pc, {
    required this.forget,
    required this.preferences,
  });
  final Computer pc;
  final VoidCallback? forget;
  final bool preferences;

  Future<void> rename(BuildContext context) async {
    final pin = pc.target?['pin'];
    var name = computerLabel(pc.target!);
    final messenger = ScaffoldMessenger.of(context);
    final result = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('电脑备注'),
        content: TextFormField(
          initialValue: name,
          autofocus: true,
          maxLength: 32,
          onChanged: (value) => name = value,
          decoration: const InputDecoration(hintText: '例如 办公室 Mac'),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, name),
            child: const Text('保存'),
          ),
        ],
      ),
    );
    if (result == null || !context.mounted || pc.target?['pin'] != pin) return;
    try {
      await pc.rename(result);
    } catch (_) {
      if (context.mounted) {
        messenger.showSnackBar(const SnackBar(content: Text('备注保存失败')));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final pin = pc.target!['pin'] as String;
    Widget permission(String title, bool allowed) => ListTile(
      title: Text(title),
      trailing: StatusLabel(
        !pc.ready
            ? '离线'
            : allowed
            ? '允许'
            : '未授权',
      ),
    );
    return GlassScaffold(
      appBar: AppBar(
        title: Text(preferences ? '通知与身份验证' : '设备详情'),
        actions: [
          if (!preferences) ...[
            IconButton(
              tooltip: '备注',
              onPressed: () => rename(context),
              icon: const Icon(Icons.edit_outlined),
            ),
            IconButton(
              tooltip: '重新连接',
              onPressed: pc.changing ? null : pc.foreground,
              icon: const Icon(Icons.refresh),
            ),
          ],
        ],
      ),
      body: SafeArea(
        child: Glass(
          margin: const EdgeInsets.fromLTRB(14, 8, 14, 12),
          child: ListView(
            children: [
              ListTile(
                leading: const Icon(Icons.computer),
                title: Text(computerLabel(pc.target!)),
                subtitle: Text('${pc.status}\n指纹 ${pin.substring(0, 12)}'),
              ),
              if (!preferences) ...[
                const Divider(),
                const ListTile(
                  title: Text('当前电脑权限'),
                  subtitle: Text('电脑端「设置 → 设备互联 → 已配对设备 → 管理权限」'),
                ),
                permission('停止自己的任务', pc.canStop),
                permission('审批自己的任务', pc.canApprove),
                permission('使用自动模式', pc.canAutoRun),
                permission('传输附件和交付物', pc.files.allowed),
                permission('检索知识库', pc.catalog.allowed.contains('knowledge')),
                permission('浏览工作目录', pc.catalog.allowed.contains('directory')),
                permission(
                  '读取工作目录文件',
                  pc.catalog.allowed.contains('workspace_read'),
                ),
                permission('查看电脑任务', pc.catalog.allowed.contains('tasks')),
                permission(
                  '选择模型与工作模式',
                  pc.catalog.allowed.contains('run_options'),
                ),
                permission('选择工作空间', pc.catalog.allowed.contains('workspaces')),
                permission(
                  '保存手机笔记',
                  pc.catalog.allowed.contains('knowledge_import'),
                ),
                permission('管理定时任务', pc.catalog.allowed.contains('schedules')),
                ListTile(
                  leading: Icon(
                    Icons.link_off_rounded,
                    color: Theme.of(context).colorScheme.error,
                  ),
                  title: const Text('忘记这台电脑'),
                  onTap: forget == null || pc.changing || pc.files.working
                      ? null
                      : () {
                          Navigator.pop(context);
                          forget!();
                        },
                ),
              ],
              if (preferences && defaultTargetPlatform == TargetPlatform.iOS)
                SwitchListTile(
                  title: const Text('审批时验证身份'),
                  subtitle: const Text(
                    '在这台电脑上允许执行命令前，使用面容 ID 或触控 ID 验证。更改此设置也需验证。',
                  ),
                  value: pc.auth.enabled,
                  onChanged: !pc.ready || pc.changing || pc.auth.busy
                      ? null
                      : (enabled) async {
                          final error = await pc.auth.verify(
                            enabled ? 'enable' : 'disable',
                          );
                          if (context.mounted &&
                              pc.target?['pin'] == pin &&
                              error != null) {
                            ScaffoldMessenger.of(
                              context,
                            ).showSnackBar(SnackBar(content: Text(error)));
                          }
                        },
                ),
              if (preferences && defaultTargetPlatform == TargetPlatform.iOS)
                SwitchListTile(
                  title: const Text('这台电脑的本地通知'),
                  subtitle: const Text('仅在后台仍连接时提醒任务更新。锁屏不显示任务内容。'),
                  value: pc.target!['localAlerts'] == true,
                  onChanged: pc.changing
                      ? null
                      : (enabled) async {
                          final granted =
                              !enabled || await TaskAlerts.requestPermission();
                          if (!context.mounted || pc.target?['pin'] != pin) {
                            return;
                          }
                          if (!granted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              const SnackBar(
                                content: Text('请在 iPhone 设置中允许 KKBot 发送通知'),
                              ),
                            );
                            return;
                          }
                          try {
                            await pc.setLocalAlerts(enabled);
                          } catch (_) {
                            if (context.mounted) {
                              ScaffoldMessenger.of(context).showSnackBar(
                                const SnackBar(content: Text('通知设置保存失败')),
                              );
                            }
                          }
                        },
                ),
              if (preferences &&
                  defaultTargetPlatform == TargetPlatform.iOS &&
                  (pc.push.environment != null || pc.push.enabled))
                SwitchListTile(
                  title: const Text('远程任务提醒'),
                  subtitle: Text(
                    pc.push.busy
                        ? '正在注册…'
                        : pc.push.enabled && pc.push.token == null
                        ? '推送不可用，请检查电脑配置、应用签名和通知权限。'
                        : '仅对之后提交的任务生效。将设备令牌交给这台电脑，通过 Apple 发送通用提醒，替代该任务的本地通知。',
                  ),
                  value: pc.push.enabled,
                  onChanged: !pc.ready || pc.changing || pc.push.busy || pc.busy
                      ? null
                      : (enabled) async {
                          final granted =
                              !enabled || await TaskAlerts.requestPermission();
                          if (!context.mounted || pc.target?['pin'] != pin) {
                            return;
                          }
                          final error = granted
                              ? await pc.push.configure(enabled)
                              : '请在 iPhone 设置中允许 KKBot 发送通知';
                          if (context.mounted && error != null) {
                            ScaffoldMessenger.of(
                              context,
                            ).showSnackBar(SnackBar(content: Text(error)));
                          }
                        },
                ),
            ],
          ),
        ),
      ),
    );
  }
}
