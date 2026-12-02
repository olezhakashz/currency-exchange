// Lab 08: NBP rates and history through the service; the client tells apart
// "our service did not answer" from "our service answered, NBP did not".
import 'dart:convert';

import 'package:currency_exchange/api/api_client.dart';
import 'package:currency_exchange/api/models.dart';
import 'package:currency_exchange/screens/rate_detail_screen.dart';
import 'package:currency_exchange/screens/rates_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response json(Object body, int status) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json'});

Map<String, dynamic> ratesBody(Map<String, dynamic> source) => {
      'effectiveDate': '2026-11-06',
      'stale': source['status'] != 'OK',
      'rates': [
        {'code': 'EUR', 'mid': 4.265, 'source': 'SAMPLE'}
      ],
      'source': source,
    };

Map<String, dynamic> historyBody(Map<String, dynamic> source, List<List<Object>> points) => {
      'code': 'EUR',
      'from': '2026-11-03',
      'to': '2026-12-02',
      'points': [
        for (final p in points) {'date': p[0], 'mid': p[1], 'source': 'NBP'}
      ],
      'source': source,
    };

const ok = {'provider': 'NBP', 'official': true, 'status': 'OK', 'checkedAt': '2026-12-02T12:40:00+00:00'};
const down = {
  'provider': 'NBP',
  'official': true,
  'status': 'UNAVAILABLE',
  'checkedAt': '2026-12-02T12:40:00+00:00',
  'message': 'NBP answered HTTP 503.'
};
const nbpError = {
  'error': {'code': 'NBP_UNAVAILABLE', 'message': 'No saved rates and NBP could not be reached.'}
};

ApiClient client(http.Response Function(http.Request) answer) => ApiClient(
    baseUrl: 'http://test', retryDelay: Duration.zero, client: MockClient((r) async => answer(r)));

Widget app(Widget w) => MaterialApp(home: w);

void main() {
  test('history is parsed, oldest first, with its source', () async {
    late Uri asked;
    final api = client((r) {
      asked = r.url;
      return json(historyBody(ok, [['2026-12-01', 4.2301], ['2026-12-02', 4.2410]]), 200);
    });
    final h = await api.getRateHistory('EUR', days: 7);
    expect(asked.path, '/rates/EUR/history');
    expect(asked.queryParameters['days'], '7');
    expect(h.points.map((p) => p.$1), ['2026-12-01', '2026-12-02']);
    expect(h.source!.status, 'OK');
    expect(h.source!.failed, isFalse);
  });

  test('503 NBP_UNAVAILABLE is an external problem, not "no connection"', () async {
    final api = client((_) => json(nbpError, 503));
    final p = await api.getRates().then<ApiProblem?>((_) => null, onError: (e) => e as ApiProblem);
    expect(p!.kind, ProblemKind.external);
    expect(p.reachedService, isTrue);
  });

  test('a service without the Lab 08 "source" field still works', () async {
    final api = client((_) => json({'effectiveDate': '2026-11-06', 'stale': false, 'rates': []}, 200));
    expect((await api.getRates()).source, isNull);
  });

  testWidgets('rates: NBP down -> saved rates with a warning', (tester) async {
    await tester.pumpWidget(app(RatesScreen(api: client((_) => json(ratesBody(down), 200)))));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('source-failed')), findsOneWidget);
    expect(find.text('NBP could not be reached'), findsOneWidget);
    expect(find.textContaining('Showing rates saved by the service (2026-11-06)'), findsOneWidget);
    expect(find.byKey(const Key('rate-EUR')), findsOneWidget, reason: 'saved rates are still shown');
    expect(find.byKey(const Key('source-substitute')), findsNothing);
  });

  testWidgets('rates: NBP fine -> no warning; substitute is labelled', (tester) async {
    await tester.pumpWidget(app(RatesScreen(api: client((_) => json(ratesBody({...ok, 'official': false}), 200)))));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('source-failed')), findsNothing);
    expect(find.byKey(const Key('source-substitute')), findsOneWidget);
  });

  testWidgets('rates: NBP down and nothing saved -> source unavailable view', (tester) async {
    await tester.pumpWidget(app(RatesScreen(api: client((_) => json(nbpError, 503)))));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('problem-external')), findsOneWidget);
    expect(find.text('Exchange-rate source unavailable'), findsOneWidget);
  });

  testWidgets('history: chart and list; switching to 7 days asks again', (tester) async {
    final asked = <String>[];
    final api = client((r) {
      asked.add(r.url.queryParameters['days']!);
      return json(historyBody(ok, [['2026-11-28', 4.2201], ['2026-12-01', 4.2301], ['2026-12-02', 4.2410]]), 200);
    });
    await tester.pumpWidget(app(RateDetailScreen(api: api, rate: const Rate('EUR', 4.2410))));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('history-chart')), findsOneWidget);
    expect(find.textContaining('3 NBP tables'), findsOneWidget);
    expect(find.text('2026-12-02'), findsOneWidget);
    await tester.tap(find.text('7 days'));
    await tester.pumpAndSettle();
    expect(asked, ['30', '7']);
  });

  testWidgets('history: NBP down, nothing saved -> source unavailable, Buy still possible', (tester) async {
    await tester.pumpWidget(app(RateDetailScreen(
        api: client((_) => json(nbpError, 503)), rate: const Rate('EUR', 4.2410))));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('problem-external')), findsOneWidget);
    expect(find.byKey(const Key('buy-sell')), findsOneWidget);
  });

  testWidgets('history: no answer from our service -> no connection view', (tester) async {
    final api = client((_) => throw http.ClientException('Network is unreachable'));
    await tester.pumpWidget(app(RateDetailScreen(api: api, rate: const Rate('EUR', 4.2410))));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('problem-noConnection')), findsOneWidget);
  });
}
