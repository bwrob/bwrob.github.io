"use strict";

class Termynal {
    constructor(container = "#termynal", options = {}) {
        this.container =
            typeof container === "string"
                ? document.querySelector(container)
                : container;
        this.pfx = `data-${options.prefix || "ty"}`;
        this.originalStartDelay = this.startDelay =
            options.startDelay ??
            (parseFloat(this.container.getAttribute(`${this.pfx}-startDelay`)) ||
                600);
        this.originalTypeDelay = this.typeDelay =
            options.typeDelay ??
            (parseFloat(this.container.getAttribute(`${this.pfx}-typeDelay`)) ||
                60);
        this.originalLineDelay = this.lineDelay =
            options.lineDelay ??
            (parseFloat(this.container.getAttribute(`${this.pfx}-lineDelay`)) ||
                500);
        this.progressLength =
            options.progressLength ||
            parseFloat(this.container.getAttribute(`${this.pfx}-progressLength`)) ||
            40;
        this.progressChar =
            options.progressChar ||
            this.container.getAttribute(`${this.pfx}-progressChar`) ||
            "█";
        this.progressPercent =
            options.progressPercent ||
            parseFloat(this.container.getAttribute(`${this.pfx}-progressPercent`)) ||
            100;
        this.cursor =
            options.cursor ||
            this.container.getAttribute(`${this.pfx}-cursor`) ||
            "▋";
        this.lineData = this.lineDataToElements(options.lineData || []);
        this.loadLines();
        if (!options.noInit) this.init();
    }

    loadLines() {
        const finish = this.generateFinish();
        finish.style.visibility = "hidden";
        this.container.appendChild(finish);
        this.lines = [...this.container.querySelectorAll(`[${this.pfx}]`)].concat(
            this.lineData
        );
        for (const line of this.lines) {
            line.style.visibility = "hidden";
            this.container.appendChild(line);
        }
        const restart = this.generateRestart();
        restart.style.visibility = "hidden";
        this.container.appendChild(restart);
        this.container.setAttribute("data-termynal", "");
    }

    init() {
        const containerStyle = getComputedStyle(this.container);
        this.container.style.minHeight =
            containerStyle.height !== "0px" ? containerStyle.height : "";

        this.container.setAttribute("data-termynal", "");
        this.container.innerHTML = "";
        for (const line of this.lines) {
            line.style.visibility = "visible";
        }
        this.start();
    }

    async start() {
        this.addFinish();
        await this._wait(this.startDelay);

        for (const line of this.lines) {
            const type = line.getAttribute(this.pfx);
            const delay =
                line.getAttribute(`${this.pfx}-delay`) ?? this.lineDelay;

            if (type === "input") {
                line.setAttribute(`${this.pfx}-cursor`, this.cursor);
                await this.type(line);
                await this._wait(delay);
            } else if (type === "progress") {
                await this.progress(line);
                await this._wait(delay);
            } else {
                this.container.appendChild(line);
                await this._wait(delay);
            }

            line.removeAttribute(`${this.pfx}-cursor`);
        }
        this.addRestart();
        this.finishElement.style.visibility = "hidden";
        this.lineDelay = this.originalLineDelay;
        this.typeDelay = this.originalTypeDelay;
        this.startDelay = this.originalStartDelay;
    }

    generateRestart() {
        const restart = document.createElement("button");
        restart.type = "button";
        restart.onclick = (e) => {
            e.preventDefault();
            this.container.innerHTML = "";
            this.init();
        };
        restart.setAttribute("data-terminal-control", "");
        restart.textContent = "restart ↻";
        return restart;
    }

    generateFinish() {
        const finish = document.createElement("button");
        finish.type = "button";
        finish.onclick = (e) => {
            e.preventDefault();
            this.lineDelay = 0;
            this.typeDelay = 0;
            this.startDelay = 0;
        };
        finish.setAttribute("data-terminal-control", "");
        finish.textContent = "fast →";
        this.finishElement = finish;
        return finish;
    }

    addRestart() {
        this.container.appendChild(this.generateRestart());
    }

    addFinish() {
        this.container.appendChild(this.generateFinish());
    }

    async type(line) {
        const chars = [...line.textContent];
        line.textContent = "";
        this.container.appendChild(line);

        for (const char of chars) {
            const delay =
                line.getAttribute(`${this.pfx}-typeDelay`) ?? this.typeDelay;
            await this._wait(delay);
            line.textContent += char;
        }
    }

    async progress(line) {
        const progressLength =
            parseFloat(line.getAttribute(`${this.pfx}-progressLength`)) ||
            this.progressLength;
        const progressChar =
            line.getAttribute(`${this.pfx}-progressChar`) || this.progressChar;
        const chars = progressChar.repeat(progressLength);
        const progressPercent =
            parseFloat(line.getAttribute(`${this.pfx}-progressPercent`)) ||
            this.progressPercent;
        line.textContent = "";
        this.container.appendChild(line);

        for (let i = 1; i <= chars.length; i++) {
            await this._wait(this.typeDelay);
            const percent = Math.round((i / chars.length) * 100);
            line.textContent = `${chars.slice(0, i)} ${percent}%`;
            if (percent >= progressPercent) {
                break;
            }
        }
    }

    _wait(time) {
        const ms = Number(time) || 0;
        if (ms <= 0) return Promise.resolve();
        return new Promise((resolve) => setTimeout(resolve, ms));
    }

    lineDataToElements(lineData) {
        return lineData.map((line) => {
            const div = document.createElement("div");
            div.innerHTML = `<span ${this._attributes(line)}>${
                line.value || ""
            }</span>`;
            return div.firstElementChild;
        });
    }

    _attributes(line) {
        let attrs = "";
        for (const prop in line) {
            if (prop === "class") {
                attrs += ` class="${line[prop]}" `;
                continue;
            }
            if (prop === "type") {
                attrs += `${this.pfx}="${line[prop]}" `;
            } else if (prop !== "value") {
                attrs += `${this.pfx}-${prop}="${line[prop]}" `;
            }
        }
        return attrs;
    }
}

(function () {
    const boot = () => {
        const prefersReducedMotion =
            window.matchMedia &&
            window.matchMedia("(prefers-reduced-motion: reduce)").matches;

        const initNode = (node) => {
            if (node.dataset.termynalInitialized) return;
            node.dataset.termynalInitialized = "1";
            const options = prefersReducedMotion
                ? { startDelay: 0, typeDelay: 0, lineDelay: 0 }
                : {};
            new Termynal(node, options);
        };

        const nodes = document.querySelectorAll(".termy[data-termynal]");
        if (!nodes.length) return;

        if ("IntersectionObserver" in window && !prefersReducedMotion) {
            const observer = new IntersectionObserver(
                (entries) => {
                    for (const entry of entries) {
                        if (entry.isIntersecting) {
                            initNode(entry.target);
                            observer.unobserve(entry.target);
                        }
                    }
                },
                { threshold: 0.15 }
            );
            nodes.forEach((node) => observer.observe(node));
        } else {
            nodes.forEach(initNode);
        }
    };

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", boot);
    } else {
        boot();
    }
})();
