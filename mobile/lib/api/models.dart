// Data the app exchanges with the web service (shapes from docs/api.md).
import 'dart:math';

class Rate {
  const Rate(this.code, this.mid);
  final String code;
  final num mid;
}

/// Lab 08: what the service says about the external source (NBP) for one answer.
///   OK         NBP answered; the data is what NBP published
///   NOT_ASKED  saved data is current, NBP was not asked
///   UNAVAILABLE / BAD_DATA  NBP failed: the data is the service's saved copy
///   NO_DATA    NBP has no table for that day or range (weekend, holiday)
///   OFF        the service has no external source configured
class SourceInfo {
  const SourceInfo(this.status, {this.official = true, this.checkedAt, this.savedAt, this.message});
  final String status;
  final bool official;
  final DateTime? checkedAt;
  final DateTime? savedAt;
  final String? message;

  bool get failed => status == 'UNAVAILABLE' || status == 'BAD_DATA';

  /// Data from tools/fake_nbp.py (simulated), not from api.nbp.pl.
  bool get substitute => !official && status != 'OFF';

  static SourceInfo? fromJson(Object? j) {
    if (j is! Map) return null;
    DateTime? t(Object? v) => v is String ? DateTime.tryParse(v)?.toLocal() : null;
    return SourceInfo(j['status'] as String? ?? 'OK',
        official: j['official'] as bool? ?? true,
        checkedAt: t(j['checkedAt']),
        savedAt: t(j['savedAt']),
        message: j['message'] as String?);
  }
}

class RatesTable {
  const RatesTable(this.effectiveDate, this.stale, this.rates, {this.source});
  final String effectiveDate;
  final bool stale;
  final List<Rate> rates;
  final SourceInfo? source;

  factory RatesTable.fromJson(Map<String, dynamic> j) => RatesTable(
        j['effectiveDate'] as String,
        j['stale'] as bool? ?? false,
        [
          for (final r in j['rates'] as List)
            Rate((r as Map)['code'] as String, r['mid'] as num),
        ],
        source: SourceInfo.fromJson(j['source']),
      );
}

/// Lab 08: GET /rates/{code}/history?days=N (NBP table A mid rates, oldest first).
class RateHistory {
  const RateHistory(this.code, this.from, this.to, this.points, {this.source});
  final String code;
  final String from;
  final String to;
  final List<(String, num)> points;
  final SourceInfo? source;

  factory RateHistory.fromJson(Map<String, dynamic> j) => RateHistory(
        j['code'] as String,
        j['from'] as String,
        j['to'] as String,
        [
          for (final p in j['points'] as List)
            ((p as Map)['date'] as String, p['mid'] as num),
        ],
        source: SourceInfo.fromJson(j['source']),
      );
}

class Wallet {
  const Wallet(this.balances);
  final Map<String, num> balances;

  factory Wallet.fromJson(Map<String, dynamic> j) =>
      Wallet(Map<String, num>.from(j['balances'] as Map));
}

enum Side { buy, sell }

class OrderRequest {
  OrderRequest({
    required this.requestId,
    required this.side,
    required this.currency,
    required this.amount,
    required this.seenRate,
  });

  final String requestId;
  final Side side;
  final String currency;
  final num amount;
  final num seenRate;

  Map<String, dynamic> toJson() => {
        'requestId': requestId,
        'side': side == Side.buy ? 'BUY' : 'SELL',
        'currency': currency,
        'amount': amount,
        'seenRate': seenRate,
      };

  /// Same order content (used to decide whether a requestId can be reused).
  bool sameContentAs(OrderRequest o) =>
      side == o.side &&
      currency == o.currency &&
      amount == o.amount &&
      seenRate == o.seenRate;
}

class OrderResult {
  OrderResult(this.status, this.raw, {this.replayed = false});

  /// CONFIRMED, REJECTED or NOT_FOUND.
  final String status;
  final Map<String, dynamic> raw;
  final bool replayed;

  String? get reason => raw['reason'] as String?;
  num? get currentRate => raw['currentRate'] as num?;
  num? get plnAmount => raw['plnAmount'] as num?;
  num? get rateUsed => raw['rateUsed'] as num?;
  Map<String, num> get balances =>
      Map<String, num>.from((raw['balances'] as Map?) ?? const {});
  Map<String, num> get needed =>
      Map<String, num>.from((raw['needed'] as Map?) ?? const {});
  Map<String, num> get available =>
      Map<String, num>.from((raw['available'] as Map?) ?? const {});

  factory OrderResult.fromJson(Map<String, dynamic> j, {bool replayed = false}) =>
      OrderResult(j['status'] as String, j, replayed: replayed);
}

/// Random UUID v4, made on the phone, so a repeated order is recognised.
String newRequestId([Random? random]) {
  final r = random ?? Random.secure();
  final b = List<int>.generate(16, (_) => r.nextInt(256));
  b[6] = (b[6] & 0x0f) | 0x40; // version 4
  b[8] = (b[8] & 0x3f) | 0x80; // variant 10xx
  final h = b.map((x) => x.toRadixString(16).padLeft(2, '0')).join();
  return '${h.substring(0, 8)}-${h.substring(8, 12)}-${h.substring(12, 16)}-'
      '${h.substring(16, 20)}-${h.substring(20)}';
}

String money(num v) => v.toStringAsFixed(2);

/// The signed-in user as the service knows them (Lab 07). The role decides
/// only what the app *shows*; the service checks the role again on every call.
class UserAccount {
  const UserAccount(this.id, this.email, this.role, {this.disabled = false});
  final int id;
  final String email;
  final String role;
  final bool disabled;

  bool get isAdmin => role == 'ADMIN';

  factory UserAccount.fromJson(Map<String, dynamic> j) => UserAccount(
      j['id'] as int, j['email'] as String, j['role'] as String,
      disabled: j['disabled'] as bool? ?? false);
}
