import assert from "node:assert/strict";
import test from "node:test";

import {
  PRIMARY_NAV,
  SIDEBAR_CONFIGS,
  isPrimaryNavActive,
  isSidebarItemActive,
  shouldHideSidebar,
} from "../lib/navigation";

test("primary navigation stays focused on five core domains", () => {
  assert.equal(PRIMARY_NAV.length, 5);
  assert.deepEqual(
    PRIMARY_NAV.map((item) => item.key),
    ["dashboard", "etf", "stocks", "strategies", "workspace"],
  );
});

test("workspace primary nav highlights across watchlist, portfolio, income and notifications", () => {
  const workspace = PRIMARY_NAV.find((item) => item.key === "workspace")!;
  assert.equal(isPrimaryNavActive(workspace, "/watchlist"), true);
  assert.equal(isPrimaryNavActive(workspace, "/portfolio"), true);
  assert.equal(isPrimaryNavActive(workspace, "/portfolio/601088"), true);
  assert.equal(isPrimaryNavActive(workspace, "/income"), true);
  assert.equal(isPrimaryNavActive(workspace, "/portfolio/income"), true);
  assert.equal(isPrimaryNavActive(workspace, "/notifications"), true);
  assert.equal(isPrimaryNavActive(workspace, "/stocks"), false);
});

test("sidebar hides automatically on data-dense detail routes", () => {
  assert.equal(shouldHideSidebar("etf", "/etf"), false);
  assert.equal(shouldHideSidebar("etf", "/etf/category"), false);
  assert.equal(shouldHideSidebar("etf", "/etf/category/红利"), false);
  assert.equal(shouldHideSidebar("etf", "/etf/compare"), false);
  assert.equal(shouldHideSidebar("etf", "/etf/510300"), true);

  assert.equal(shouldHideSidebar("stocks", "/stocks"), false);
  assert.equal(shouldHideSidebar("stocks", "/stocks/grid"), false);
  assert.equal(shouldHideSidebar("stocks", "/stocks/industry/银行"), false);
  assert.equal(shouldHideSidebar("stocks", "/stocks/601088"), true);

  assert.equal(shouldHideSidebar("strategies", "/strategies"), false);
  assert.equal(shouldHideSidebar("strategies", "/strategies/history"), false);
  assert.equal(shouldHideSidebar("strategies", "/strategies/dual-ma"), true);

  assert.equal(shouldHideSidebar("workspace", "/watchlist"), false);
  assert.equal(shouldHideSidebar("workspace", "/portfolio"), false);
  assert.equal(shouldHideSidebar("workspace", "/income"), false);
  assert.equal(shouldHideSidebar("workspace", "/portfolio/income"), false);
  assert.equal(shouldHideSidebar("workspace", "/notifications"), false);
  assert.equal(shouldHideSidebar("workspace", "/portfolio/601088"), true);
  assert.equal(shouldHideSidebar("workspace", "/portfolio/601088/dividends"), true);
  assert.equal(shouldHideSidebar("workspace", "/portfolio/601088/transactions"), true);

  assert.equal(shouldHideSidebar("admin", "/admin/users"), false);
  assert.equal(shouldHideSidebar("admin", "/admin/users/42"), false);
});

test("sidebar item matching distinguishes exact root pages from prefix sub-sections", () => {
  const stockItems = SIDEBAR_CONFIGS.stocks.groups.flatMap((g) => g.items);
  const dividend = stockItems.find((i) => i.href === "/stocks")!;
  const industry = stockItems.find((i) => i.href === "/stocks/industry")!;

  assert.equal(isSidebarItemActive(dividend, "/stocks"), true);
  assert.equal(isSidebarItemActive(dividend, "/stocks/"), true);
  assert.equal(isSidebarItemActive(dividend, "/stocks/grid"), false);
  assert.equal(isSidebarItemActive(industry, "/stocks/industry"), true);
  assert.equal(isSidebarItemActive(industry, "/stocks/industry/煤炭"), true);

  const workspaceItems = SIDEBAR_CONFIGS.workspace.groups.flatMap((g) => g.items);
  const portfolio = workspaceItems.find((i) => i.href === "/portfolio")!;
  const income = workspaceItems.find((i) => i.href === "/income")!;
  assert.equal(isSidebarItemActive(portfolio, "/portfolio"), true);
  assert.equal(isSidebarItemActive(portfolio, "/portfolio/income"), false);
  assert.equal(isSidebarItemActive(income, "/income"), true);
  assert.equal(isSidebarItemActive(income, "/portfolio/income"), true);
});
