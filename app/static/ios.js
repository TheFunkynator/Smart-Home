// Gemeinsame Einstellungen für alle Diagramme im Stil von iOS.
(function () {
  if (typeof Chart === "undefined") return;
  const d = Chart.defaults;
  d.font.family = '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", system-ui, Roboto, sans-serif';
  d.font.size = 12;
  d.animation.duration = 400;
  d.elements.line.borderWidth = 2.5;
  d.elements.bar.borderRadius = 6;
  d.elements.bar.borderSkipped = false;
  d.plugins.legend.labels.usePointStyle = true;
  d.plugins.legend.labels.pointStyle = "circle";
  d.plugins.tooltip.backgroundColor = "rgba(28, 28, 30, 0.94)";
  d.plugins.tooltip.titleColor = "#ffffff";
  d.plugins.tooltip.bodyColor = "#ebebf0";
  d.plugins.tooltip.cornerRadius = 12;
  d.plugins.tooltip.padding = 10;
  d.plugins.tooltip.boxPadding = 4;
  d.plugins.tooltip.titleFont = { weight: "600", size: 13 };
  d.plugins.tooltip.usePointStyle = true;
})();
