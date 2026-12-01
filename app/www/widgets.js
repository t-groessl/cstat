// Lets plotly 5 charts clean up after themselves under shinywidgets 0.8.
// On every re-render shinywidgets takes the old chart out of the DOM, calls view.destroy() if there
// is one (plotly 5 has none), deletes view.model and calls view.remove(). Plotly 5's remove() needs
// the node in the document and the model in place; otherwise it fails before dropping its window
// resize listener, and dead charts pile up. So destroy() runs remove() while both are there, and
// the later calls do nothing.
(() => {
  const patch = () => {
    if (!window.require?.defined?.("jupyterlab-plotly")) return;
    const { FigureView } = window.require("jupyterlab-plotly");
    if (!FigureView || FigureView.prototype.destroy) return;
    FigureView.prototype.destroy = function () {
      const host = document.createElement("div");
      if (!this.el.isConnected) {
        host.hidden = true;
        document.body.appendChild(host).appendChild(this.el);
      }
      try {
        this.remove();
      } finally {
        this.remove = () => this;
        host.remove();
      }
    };
    // Between leaving the DOM and being closed, an old chart still hears window resizes, and a
    // resize under way can finish after the model is gone. Plotly reads model and el from `this`.
    const autosize = FigureView.prototype.autosizeFigure;
    FigureView.prototype.autosizeFigure = function () {
      if (!this.el.isConnected || !this.model) return;
      autosize.call({
        model: this.model,
        el: this.el,
        _sendLayoutDelta: (id) => { if (this.model) this._sendLayoutDelta(id); },
      });
    };
  };
  // The plotly module is loaded with the first chart, so look again whenever an output gets a value.
  document.addEventListener("DOMContentLoaded", () => $(document).on("shiny:value", patch));
})();
