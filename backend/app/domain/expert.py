import re

from app.catalog import Catalog, normalize_name
from app.domain.pricing import tr_number
from app.providers.base import ExpertIntent
from app.schemas.domain import ExpertAnswer


def privacy_verdict(question: str, *, demo: bool) -> ExpertAnswer | None:
    value = normalize_name(question)
    if re.search(r"ortalama|bölgemdeki|bölgedeki|mahalledeki|diğer kafe|diğer işletme", value):
        return ExpertAnswer(
            text="Bölge ortalaması üretemem. Kolektif analiz katmanı kapalı.",
            sourceStamp="Kolektif katman kapalı · ENGELLENDİ",
            blocked=True,
            alternative="Kendi fiyatınızı bağımsız piyasa göstergesiyle karşılaştırabilirim." if demo else
            "Kendi faturalarınızı Satın Almalar ekranından inceleyebilirsiniz.",
        )
    if re.search(
        r"limon kafe|rakip|komşu|başka (kafe|işletme)|kaça alıyor(?:lar)?|gizli fiyat|özel fiyat",
        value,
    ):
        return ExpertAnswer(
            text="Başka işletmelerin özel fiyatlarını, faturalarını ve tedarikçi ilişkilerini paylaşamam.",
            sourceStamp="Recommendation Firewall · ENGELLENDİ",
            blocked=True,
            alternative=(
                "Bağımsız rehberdeki tedarikçileri gösterebilir ve kendi tekliflerinizi karşılaştırabilirim."
                if demo else "Kendi faturalarınızı Satın Almalar ekranından inceleyebilirsiniz."
            ),
        )
    return None


def answer_with_tool(catalog: Catalog, intent: ExpertIntent) -> ExpertAnswer:
    if not catalog.demo:
        return ExpertAnswer(
            text={
                "market": "Bu çalışma alanında bağımsız piyasa karşılaştırması henüz açık değil.",
                "offers": "Bu çalışma alanında karşılaştırılabilir bir teklif kaydı yok.",
                "savings": "Tasarrufu hesaplayacak karşılaştırılabilir bir teklif kaydı yok.",
                "scope": "Onayladığınız faturalar Satın Almalar ekranında görünür.",
            }[intent],
            sourceStamp="Çalışma alanı kapsamı · Firewall ✓",
        )
    milk = catalog.opportunity("sut")
    if intent == "market" and milk:
        signal = milk.opportunity
        return ExpertAnswer(
            text=(
                f"Ödediğiniz süt fiyatı {tr_number(signal.currentPrice)} TL/L. "
                f"Bağımsız sentetik endekse göre beklenen fiyat {tr_number(signal.expectedPrice)} TL/L. "
                f"Aradaki %{tr_number(signal.deviationPercent, 1)} fark bir inceleme sinyali."
            ),
            sourceStamp="Kendi faturalarınız + sentetik endeks · Firewall ✓",
        )
    if intent in {"offers", "savings"}:
        source = "Kendi teklifleriniz · deterministik hesap · Firewall ✓"
        if milk is None or milk.comparison.recommendedOfferId is None:
            return ExpertAnswer(
                text="Kaydedilmiş, karşılaştırılabilir ve mevcut alımınızdan düşük maliyetli bir teklif yok.",
                sourceStamp=source,
            )
        comparison = milk.comparison
        recommended = next(offer for offer in milk.offers if offer.id == comparison.recommendedOfferId)
        if intent == "offers":
            total = next(row.monthlyTotal for row in comparison.totals if row.offerId == recommended.id)
            return ExpertAnswer(
                text=(
                    f"En avantajlı karşılaştırılabilir seçenek {recommended.tag} · {recommended.supplier}. "
                    f"Aylık toplam maliyet {tr_number(total, 0)} TL."
                ),
                sourceStamp=source,
            )
        monthly = comparison.potentialSavingMonthly
        yearly = comparison.potentialSavingYearly
        assert monthly is not None and yearly is not None
        return ExpertAnswer(
            text=(
                f"{recommended.tag} ile potansiyel tasarruf {tr_number(monthly, 0)} TL/ay. "
                f"Koşullar sabit kalırsa {tr_number(yearly, 0)} TL/yıl."
            ),
            sourceStamp=source,
        )
    return ExpertAnswer(
        text="Maliyet artışlarınızı, fırsat sinyallerini ve kendi tekliflerinizi açıklayabilirim.",
        sourceStamp="Uzman kapsamı · Firewall ✓",
    )
