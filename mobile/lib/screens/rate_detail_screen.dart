// Lab 08: one currency. Historical NBP rates (GET /rates/{code}/history) and
// the way to buy or sell it.
//
// States: loading; success (chart + list); success with a warning when NBP
// failed and the service answered with what it had saved; "exchange-rate
// source unavailable" when NBP failed and nothing is saved (503); "no
// connection to the service" when our own service did not answer.
import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../api/models.dart';
import '../widgets/status_views.dart';
import 'order_screen.dart';

class RateDetailScreen extends StatefulWidget {
  const RateDetailScreen({super.key, required this.api, required this.rate});
  final ApiClient api;
  final Rate rate;

  @override
  State<RateDetailScreen> createState() => _RateDetailScreenState();
}

class _RateDetailScreenState extends State<RateDetailScreen> {
  int _days = 30;
  RateHistory? _history;
  ApiProblem? _problem;
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _problem = null;
    });
    try {
      final h = await widget.api.getRateHistory(widget.rate.code, days: _days);
      if (mounted) setState(() => _history = h);
    } on ApiProblem catch (p) {
      if (mounted) {
        setState(() {
          _problem = p;
          _history = null;
        });
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final r = widget.rate;
    return Scaffold(
      appBar: AppBar(title: Text('${r.code} / PLN'), actions: [
        IconButton(
            key: const Key('refresh-history'),
            tooltip: 'Refresh',
            onPressed: _loading ? null : _load,
            icon: const Icon(Icons.refresh)),
      ]),
      body: Column(children: [
        ListTile(
          title: Text('${r.mid.toStringAsFixed(4)} PLN',
              style: Theme.of(context).textTheme.headlineSmall),
          subtitle: const Text('Latest NBP mid rate saved by the service'),
          trailing: FilledButton.icon(
            key: const Key('buy-sell'),
            onPressed: () => Navigator.of(context).push(MaterialPageRoute(
                builder: (_) => OrderScreen(api: widget.api, rate: r))),
            icon: const Icon(Icons.swap_horiz),
            label: const Text('Buy / sell'),
          ),
        ),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
          child: SegmentedButton<int>(
            key: const Key('days'),
            segments: const [
              ButtonSegment(value: 7, label: Text('7 days')),
              ButtonSegment(value: 30, label: Text('30 days')),
              ButtonSegment(value: 90, label: Text('90 days')),
            ],
            selected: {_days},
            onSelectionChanged: _loading
                ? null
                : (s) {
                    _days = s.first;
                    _load();
                  },
          ),
        ),
        const Divider(height: 1),
        Expanded(child: _body()),
      ]),
    );
  }

  Widget _body() {
    if (_loading) return const LoadingView('Loading NBP history...');
    final p = _problem;
    if (p != null) return ProblemView(p, onRetry: _load);
    final h = _history!;
    final src = h.source;
    return ListView(key: const Key('history'), children: [
      if (src != null) SourceBanner(source: src, dataDate: h.points.isEmpty ? 'none' : h.points.last.$1),
      if (h.points.isEmpty)
        Padding(
          key: const Key('history-empty'),
          padding: const EdgeInsets.all(24),
          child: Text(src?.status == 'NO_DATA'
              ? 'NBP published no table between ${h.from} and ${h.to}.'
              : 'No saved rates between ${h.from} and ${h.to}.'),
        )
      else ...[
        _Summary(h),
        SizedBox(
          height: 160,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
            child: CustomPaint(
              key: const Key('history-chart'),
              painter: _LinePainter([for (final p in h.points) p.$2.toDouble()],
                  Theme.of(context).colorScheme.primary),
            ),
          ),
        ),
        const Divider(height: 1),
        for (final p in h.points.reversed)
          ListTile(
            dense: true,
            title: Text(p.$1),
            trailing: Text('${p.$2.toStringAsFixed(4)} PLN'),
          ),
      ],
    ]);
  }
}

class _Summary extends StatelessWidget {
  const _Summary(this.h);
  final RateHistory h;

  @override
  Widget build(BuildContext context) {
    final mids = [for (final p in h.points) p.$2];
    final first = mids.first, last = mids.last;
    final lo = mids.reduce((a, b) => a < b ? a : b);
    final hi = mids.reduce((a, b) => a > b ? a : b);
    final change = (last - first) / first * 100;
    final color = change >= 0 ? Colors.teal.shade700 : Colors.red.shade700;
    return Padding(
      key: const Key('history-summary'),
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
      child: Wrap(spacing: 16, runSpacing: 4, children: [
        Text('${h.points.length} NBP tables, ${h.points.first.$1} to ${h.points.last.$1}'),
        Text('min ${lo.toStringAsFixed(4)}  max ${hi.toStringAsFixed(4)}'),
        Text('${change >= 0 ? '+' : ''}${change.toStringAsFixed(2)} %',
            style: TextStyle(color: color, fontWeight: FontWeight.w600)),
      ]),
    );
  }
}

/// Simple line chart of the mid rates (no chart package needed).
class _LinePainter extends CustomPainter {
  _LinePainter(this.values, this.color);
  final List<double> values;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    if (values.isEmpty) return;
    final lo = values.reduce((a, b) => a < b ? a : b);
    final hi = values.reduce((a, b) => a > b ? a : b);
    final span = (hi - lo) == 0 ? 1.0 : hi - lo;
    Offset at(int i) => Offset(
        values.length == 1 ? size.width / 2 : size.width * i / (values.length - 1),
        size.height - (values[i] - lo) / span * size.height);
    final grid = Paint()
      ..color = Colors.grey.shade300
      ..strokeWidth = 1;
    canvas.drawLine(Offset(0, 0), Offset(size.width, 0), grid);
    canvas.drawLine(Offset(0, size.height), Offset(size.width, size.height), grid);
    final path = Path()..moveTo(at(0).dx, at(0).dy);
    for (var i = 1; i < values.length; i++) {
      path.lineTo(at(i).dx, at(i).dy);
    }
    canvas.drawPath(
        path,
        Paint()
          ..color = color
          ..strokeWidth = 2
          ..style = PaintingStyle.stroke);
    canvas.drawCircle(at(values.length - 1), 4, Paint()..color = color);
  }

  @override
  bool shouldRepaint(_LinePainter old) => old.values != values || old.color != color;
}
