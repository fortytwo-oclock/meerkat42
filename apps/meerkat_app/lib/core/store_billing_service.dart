import 'dart:async';
import 'dart:io';

import 'package:in_app_purchase/in_app_purchase.dart';

/// Cross-platform Apple App Store (StoreKit 2) & Google Play Billing wrapper.
/// Safely no-ops on desktop/test environments without store billing support.
class StoreBillingService {
  StreamSubscription<List<PurchaseDetails>>? _subscription;
  bool _available = false;
  Map<String, ProductDetails> productsById = const {};

  bool get isSupportedPlatform =>
      Platform.isIOS || Platform.isAndroid || Platform.isMacOS;

  bool get isAvailable => _available;

  String get storeName => Platform.isAndroid ? 'google' : 'apple';

  Future<void> initialize({
    required Set<String> productIds,
    required Future<void> Function(PurchaseDetails details) onVerifiedPurchase,
    required void Function(String message) onStatusMessage,
  }) async {
    if (!isSupportedPlatform) return;
    try {
      final iap = InAppPurchase.instance;
      _available = await iap.isAvailable();
      if (!_available) return;

      await _subscription?.cancel();
      _subscription = iap.purchaseStream.listen(
        (purchases) async {
          for (final purchase in purchases) {
            if (purchase.status == PurchaseStatus.pending) {
              onStatusMessage('Confirming purchase with the store…');
            } else if (purchase.status == PurchaseStatus.error) {
              onStatusMessage(
                'Store purchase error: ${purchase.error?.message ?? 'cancelled'}',
              );
            } else if (purchase.status == PurchaseStatus.purchased ||
                purchase.status == PurchaseStatus.restored) {
              try {
                await onVerifiedPurchase(purchase);
              } catch (e) {
                onStatusMessage('Verification error: $e');
              }
            }
            if (purchase.pendingCompletePurchase) {
              await iap.completePurchase(purchase);
            }
          }
        },
        onError: (Object err) {
          onStatusMessage('Store billing stream error: $err');
        },
      );

      if (productIds.isNotEmpty) {
        final response = await iap.queryProductDetails(productIds);
        productsById = {
          for (final p in response.productDetails) p.id: p,
        };
      }
    } catch (_) {
      _available = false;
    }
  }

  Future<bool> buySubscription(String productId) async {
    final details = productsById[productId];
    if (!_available || details == null) return false;
    final param = PurchaseParam(productDetails: details);
    return InAppPurchase.instance.buyNonConsumable(purchaseParam: param);
  }

  Future<void> restorePurchases() async {
    if (!_available) return;
    await InAppPurchase.instance.restorePurchases();
  }

  Future<void> dispose() async {
    await _subscription?.cancel();
    _subscription = null;
  }
}
