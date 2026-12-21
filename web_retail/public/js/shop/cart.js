// 장바구니 — 휴대폰 안(localStorage)에만 저장. 결제할 때 Firestore orders 로 올라간다.
const KEY = "retail_cart";
const read = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; } };
const write = (c) => localStorage.setItem(KEY, JSON.stringify(c));

export const cart = {
  items() { return Object.entries(read()).map(([sku, qty]) => ({ sku, qty })).filter((i) => i.qty > 0); },
  count() { return this.items().reduce((a, i) => a + i.qty, 0); },
  qty(sku) { return read()[sku] || 0; },
  // 담기 가능한지 검사: 남은 재고 · 상품당 최대 · 주문당 최대 (서버도 접수 때 다시 확인)
  canAdd(sku, avail, s) {
    const c = read(), now = c[sku] || 0, total = this.count();
    if (now + 1 > avail) return "남은 수량이 없어요";
    if (now + 1 > s.max_qty_per_item) return `한 상품은 ${s.max_qty_per_item}개까지 담을 수 있어요`;
    if (total + 1 > s.max_items_per_order) return `한 번에 ${s.max_items_per_order}개까지 주문할 수 있어요`;
    return null;
  },
  add(sku, n = 1) { const c = read(); c[sku] = Math.max(0, (c[sku] || 0) + n); if (!c[sku]) delete c[sku]; write(c); },
  remove(sku) { const c = read(); delete c[sku]; write(c); },
  clear() { write({}); },
};
