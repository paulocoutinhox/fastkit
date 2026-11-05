import { beforeEach, describe, expect, it, vi } from "vitest";

import { answering } from "../helpers/api";
import { createTestRouter } from "../helpers/router";
import App from "@/App.vue";
import { api } from "@/api/client";
import DeleteConfirm from "@/components/resource/DeleteConfirm.vue";
import { useAuthStore } from "@/stores/auth";
import { useMetaStore } from "@/stores/meta";
import { usePermissionsStore } from "@/stores/permissions";
import { useUiStore } from "@/stores/ui";
import DashboardView from "@/views/DashboardView.vue";
import LoginView from "@/views/LoginView.vue";
import NotFoundView from "@/views/NotFoundView.vue";
import ProfileView from "@/views/ProfileView.vue";
import ResourceDetailView from "@/views/ResourceDetailView.vue";
import ResourceFormView from "@/views/ResourceFormView.vue";
import ResourceListView from "@/views/ResourceListView.vue";
import { flushPromises, mount } from "@vue/test-utils";

const TENANT = { id: 1, code: "acme", name: "Acme", domain: "acme.test", title: null, email_contact: null, active: true, meta: {}, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" };

function mountView(component, router) {
    return mount(component, { global: { plugins: [router] } });
}

// The lookup draws its panel outside the field, so its options are looked for across the tree.
async function chooseOption(wrapper, index = 0) {
    await wrapper.findAll("div.fixed li button")[index].trigger("click");
    await flushPromises();
}

describe("LoginView", () => {
    let router;

    beforeEach(() => {
        router = createTestRouter("/login");
        answering([], { "/meta/captcha": { provider: "disabled", token: "", image: "", siteKey: "" } });
    });

    it("signs in and goes to the dashboard", async () => {
        vi.spyOn(api, "post").mockResolvedValue({ token: "abc", user: { id: 1, username: "root" } });

        const push = vi.spyOn(router, "push");
        const wrapper = mountView(LoginView, router);

        await wrapper.find("#login").setValue("root");
        await wrapper.find("#password").setValue("s3cret-password");
        await wrapper.find("form").trigger("submit");
        await flushPromises();

        expect(useAuthStore().isSignedIn).toBe(true);
        expect(push).toHaveBeenCalledWith({ name: "dashboard" });
    });

    it("brings the operator back to the screen they opened, and never to one outside the panel", async () => {
        vi.spyOn(api, "post").mockResolvedValue({ token: "abc", user: { id: 1, username: "root" } });

        const push = vi.spyOn(router, "push");

        for (const [next, landing] of [
            ["/users/5/edit", "/users/5/edit"],
            ["//evil.test/users", { name: "dashboard" }],
            ["/login", { name: "dashboard" }],
        ]) {
            await router.replace({ path: "/login", query: { next } });
            const wrapper = mountView(LoginView, router);
            await flushPromises();

            await wrapper.find("form").trigger("submit");
            await flushPromises();

            expect(push).toHaveBeenLastCalledWith(landing);
            wrapper.unmount();
        }
    });

    it("says the server did not answer instead of drawing a form nothing can send", async () => {
        vi.spyOn(api, "get").mockRejectedValue({ message: "The server did not answer." });

        const wrapper = mountView(LoginView, router);
        await flushPromises();

        expect(wrapper.text()).toContain("The server did not answer.");
    });

    it("shows what the api refused", async () => {
        vi.spyOn(api, "post").mockRejectedValue({ message: "The login or the password is incorrect." });

        const wrapper = mountView(LoginView, router);
        await flushPromises();

        await wrapper.find("form").trigger("submit");
        await flushPromises();

        expect(wrapper.text()).toContain("The login or the password is incorrect.");
    });

    it("draws the challenge the environment declares and sends what was typed", async () => {
        answering([], { "/meta/captcha": { provider: "image", token: "signed-token", image: "data:image/png;base64,AAA", siteKey: "" } });

        const post = vi.spyOn(api, "post").mockResolvedValue({ token: "abc", user: { id: 1, username: "root" } });
        const wrapper = mountView(LoginView, router);

        await flushPromises();

        expect(wrapper.find("img").attributes("src")).toBe("data:image/png;base64,AAA");

        await wrapper.find("#login").setValue("root");
        await wrapper.find("#password").setValue("s3cret-password");
        await wrapper.find("#captcha").setValue("ab12c");
        await wrapper.find("form").trigger("submit");
        await flushPromises();

        expect(post).toHaveBeenCalledWith("/admin/signin", { login: "root", password: "s3cret-password", captchaAnswer: "ab12c", captchaToken: "signed-token" });
    });

    it("draws a new challenge once one was refused", async () => {
        const get = answering([], { "/meta/captcha": { provider: "image", token: "signed-token", image: "data:image/png;base64,AAA", siteKey: "" } });

        vi.spyOn(api, "post").mockRejectedValue({ message: "The challenge was not answered correctly." });

        const wrapper = mountView(LoginView, router);

        await flushPromises();
        await wrapper.find("form").trigger("submit");
        await flushPromises();

        // The challenge and not every call, because the screen also asks the meta for the name it draws.
        expect(get.mock.calls.filter(([path]) => path === "/meta/captcha")).toHaveLength(2);
        expect(wrapper.find("#captcha").element.value).toBe("");
    });

    it("keeps the chosen locale", async () => {
        const wrapper = mountView(LoginView, router);

        await wrapper.find("select").setValue("pt");

        expect(wrapper.text()).toContain("Entrar no admin");
    });
});

describe("DashboardView", () => {
    it("counts what each tile points at", async () => {
        vi.spyOn(api, "get").mockResolvedValue({ count: 7, items: [] });
        usePermissionsStore().reachable = ["tenants", "users", "products", "subscriptions", "plans", "app-events"];

        const meta = useMetaStore();
        meta.environment = "local";
        meta.storageBaseUrl = "/media";

        const wrapper = mountView(DashboardView, createTestRouter());

        await flushPromises();

        expect(wrapper.text()).toContain("7");
        expect(wrapper.text()).toContain("local");
    });

    it("keeps a tile the api could not answer readable", async () => {
        vi.spyOn(api, "get").mockRejectedValue(new Error("offline"));
        usePermissionsStore().reachable = ["tenants"];

        const wrapper = mountView(DashboardView, createTestRouter());

        await flushPromises();

        expect(wrapper.text()).toContain("—");
    });
});

describe("NotFoundView", () => {
    it("offers the way back", async () => {
        const router = createTestRouter();
        const push = vi.spyOn(router, "push");
        const wrapper = mountView(NotFoundView, router);

        expect(wrapper.text()).toContain("This page does not exist.");

        await wrapper.find("main button").trigger("click");

        expect(push).toHaveBeenCalledWith({ name: "dashboard" });
    });
});

describe("ResourceListView", () => {
    it.each([
        [true, true],
        [false, false],
    ])("draws the brand column of a grid only where the instance serves many brands (%s)", async (brands, drawn) => {
        const router = createTestRouter("/users");
        await router.isReady();
        usePermissionsStore().brands = brands;
        vi.spyOn(api, "get").mockResolvedValue({ count: 1, items: [{ id: 1, username: "root", email: "root@acme.com", role: "administrator", reachesShared: false, status: "active", tenant: null, createdAt: "2026-07-29T12:00:00Z" }] });

        const wrapper = mountView(ResourceListView, router);
        await flushPromises();

        const headers = wrapper.findAll("thead th").map((header) => header.text().toLowerCase());

        expect(headers.includes("tenant")).toBe(drawn);
        expect(headers.includes("reaches shared rows")).toBe(drawn);
    });

    it("dismisses a deletion target when the resource changes", async () => {
        const router = createTestRouter("/tenants");
        await router.isReady();
        vi.spyOn(api, "get").mockResolvedValue({ count: 1, items: [TENANT] });
        const wrapper = mountView(ResourceListView, router);
        await flushPromises();
        await wrapper.findAll("tbody tr td:last-child button")[2].trigger("click");
        expect(wrapper.findComponent(DeleteConfirm).props("open")).toBe(true);

        await router.push("/users");
        await flushPromises();

        expect(wrapper.findComponent(DeleteConfirm).props("open")).toBe(false);
    });

    let router;

    beforeEach(async () => {
        router = createTestRouter("/tenants");
        await router.isReady();
    });

    it("lists what the api answers", async () => {
        vi.spyOn(api, "get").mockResolvedValue({ count: 1, limit: 25, offset: 0, items: [TENANT] });

        const wrapper = mountView(ResourceListView, router);

        await flushPromises();

        expect(wrapper.text()).toContain("Acme");
        expect(wrapper.text()).toContain("1 records");
    });

    it("opens the create screen", async () => {
        vi.spyOn(api, "get").mockResolvedValue({ count: 0, items: [] });

        const push = vi.spyOn(router, "push");
        const wrapper = mountView(ResourceListView, router);

        await flushPromises();
        await wrapper
            .findAll("button")
            .find((button) => button.text().includes("New"))
            .trigger("click");

        expect(push).toHaveBeenCalledWith({ name: "resource-create", params: { resource: "tenants" } });
    });

    it("narrows by search and clears the filters", async () => {
        vi.useFakeTimers();

        const request = vi.spyOn(api, "get").mockResolvedValue({ count: 0, items: [] });
        const wrapper = mountView(ResourceListView, router);

        await vi.advanceTimersByTimeAsync(0);
        await wrapper.find("#filter-search").setValue("acme");
        await vi.advanceTimersByTimeAsync(400);

        expect(request.mock.calls.at(-1)[1]).toMatchObject({ search: "acme" });

        const before = request.mock.calls.length;

        await wrapper
            .findAll("button")
            .find((button) => button.text().includes("Clear"))
            .trigger("click");
        await vi.advanceTimersByTimeAsync(400);

        // Clearing loads once, and the search it emptied does not come back a moment later to load again from the first page.
        expect(request.mock.calls.length).toBe(before + 1);
        expect(request.mock.calls.at(-1)[1]).toMatchObject({ search: "" });

        vi.useRealTimers();
    });

    it("narrows by a declared filter", async () => {
        const request = vi.spyOn(api, "get").mockResolvedValue({ count: 0, items: [] });
        const wrapper = mountView(ResourceListView, router);

        await flushPromises();
        await wrapper.find("#field-active").setValue("true");
        await flushPromises();

        expect(request.mock.calls.at(-1)[1]).toMatchObject({ active: "true" });
    });

    it("sorts and walks the pages", async () => {
        const request = vi.spyOn(api, "get").mockResolvedValue({ count: 60, limit: 25, offset: 0, items: [TENANT] });
        const wrapper = mountView(ResourceListView, router);

        await flushPromises();

        expect(request.mock.calls.at(-1)[1], "opens on the newest primary key").toMatchObject({ ordering: "-id" });

        await wrapper.find("thead button").trigger("click");
        await flushPromises();

        expect(request.mock.calls.at(-1)[1], "clicking the id header flips it").toMatchObject({ ordering: "id" });

        await wrapper.findAll("thead button")[2].trigger("click");
        await flushPromises();

        expect(request.mock.calls.at(-1)[1], "another column sorts by itself").toMatchObject({ ordering: "name" });

        await wrapper.findAll("button").at(-1).trigger("click");
        await flushPromises();

        expect(request.mock.calls.at(-1)[1]).toMatchObject({ offset: 25 });
    });

    it("deletes after the confirmation", async () => {
        vi.spyOn(api, "get").mockResolvedValue({ count: 1, limit: 25, offset: 0, items: [TENANT] });

        const remove = vi.spyOn(api, "remove").mockResolvedValue(null);
        const wrapper = mountView(ResourceListView, router);

        await flushPromises();
        await wrapper.findAll("tbody tr td:last-child button")[2].trigger("click");
        await flushPromises();

        expect(wrapper.text()).toContain("Delete “Acme”?");

        await wrapper.findAll("footer button")[1].trigger("click");
        await flushPromises();

        expect(remove).toHaveBeenCalledWith("/tenants/1");
        expect(useUiStore().toasts.at(-1).tone).toBe("success");
    });

    it("goes back a page when the row it deleted was the last one on its page", async () => {
        // Reloading the same offset answered an empty page past the end, drawn as "No records" under "Page 2 of 1".
        const request = vi.spyOn(api, "get").mockResolvedValue({ count: 26, limit: 25, offset: 0, items: [TENANT] });

        vi.spyOn(api, "remove").mockResolvedValue(null);
        const wrapper = mountView(ResourceListView, router);

        await flushPromises();
        await wrapper.findAll("button").at(-1).trigger("click");
        await flushPromises();

        expect(request.mock.calls.at(-1)[1]).toMatchObject({ offset: 25 });

        await wrapper.findAll("tbody tr td:last-child button")[2].trigger("click");
        await flushPromises();
        await wrapper.findAll("footer button")[1].trigger("click");
        await flushPromises();

        expect(request.mock.calls.at(-1)[1]).toMatchObject({ offset: 0 });
    });

    it("reports a delete the api refused", async () => {
        vi.spyOn(api, "get").mockResolvedValue({ count: 1, limit: 25, offset: 0, items: [TENANT] });
        vi.spyOn(api, "remove").mockRejectedValue({ message: "This record is referenced by others." });

        const wrapper = mountView(ResourceListView, router);

        await flushPromises();
        await wrapper.findAll("tbody tr td:last-child button")[2].trigger("click");
        await wrapper.findAll("footer button")[1].trigger("click");
        await flushPromises();

        expect(useUiStore().toasts.at(-1).tone).toBe("error");
    });

    it("says on the page that the listing was refused, because an empty grid reads as no records", async () => {
        vi.spyOn(api, "get").mockRejectedValue({ message: "offline" });

        const view = mountView(ResourceListView, router);

        await flushPromises();

        expect(view.text()).toContain("offline");
    });

    it("opens a record for reading and for editing", async () => {
        vi.spyOn(api, "get").mockResolvedValue({ count: 1, limit: 25, offset: 0, items: [TENANT] });

        const push = vi.spyOn(router, "push");
        const wrapper = mountView(ResourceListView, router);

        await flushPromises();

        const actions = wrapper.findAll("tbody tr td:last-child button");

        await actions[0].trigger("click");
        await actions[1].trigger("click");

        expect(push).toHaveBeenCalledWith({ name: "resource-detail", params: { resource: "tenants", id: 1 } });
        expect(push).toHaveBeenCalledWith({ name: "resource-edit", params: { resource: "tenants", id: 1 } });
    });

    it("takes a clicked row to the edit screen of a writable resource", async () => {
        vi.spyOn(api, "get").mockResolvedValue({ count: 1, limit: 25, offset: 0, items: [TENANT] });

        const push = vi.spyOn(router, "push");
        const wrapper = mountView(ResourceListView, router);

        await flushPromises();
        await wrapper.find("tbody tr").trigger("click");

        expect(push).toHaveBeenCalledWith({ name: "resource-edit", params: { resource: "tenants", id: 1 } });
    });

    it("takes a clicked row to the read screen of a read only resource", async () => {
        const grants = createTestRouter("/benefit-grants");
        await grants.isReady();

        vi.spyOn(api, "get").mockResolvedValue({ count: 1, limit: 25, offset: 0, items: [{ id: 3, grantKey: "1:activation", status: "completed", grantedQuantity: 1, scheduledAt: "2026-07-29T12:00:00Z" }] });

        const push = vi.spyOn(grants, "push");
        const wrapper = mountView(ResourceListView, grants);

        await flushPromises();
        await wrapper.find("tbody tr").trigger("click");

        expect(push).toHaveBeenCalledWith({ name: "resource-detail", params: { resource: "benefit-grants", id: 3 } });
    });
});

describe("ResourceListView filters", () => {
    it("empties the filters narrowed by the one that moved", async () => {
        const router = createTestRouter("/external-products");
        await router.isReady();

        const request = vi.spyOn(api, "get").mockImplementation((path) =>
            path.includes("/lookup")
                ? Promise.resolve({
                      items: [
                          { id: 7, label: "Monthly" },
                          { id: 8, label: "Yearly" },
                      ],
                  })
                : Promise.resolve({ count: 0, limit: 25, offset: 0, items: [] }),
        );

        const wrapper = mountView(ResourceListView, router);

        await flushPromises();
        await wrapper.find("#field-integrationId").trigger("click");
        await flushPromises();
        await chooseOption(wrapper, 0);
        await flushPromises();
        await wrapper.find("#field-planId").trigger("click");
        await flushPromises();
        await chooseOption(wrapper, 0);
        await flushPromises();

        expect(request.mock.calls.filter((call) => call[0] === "/external-products").at(-1)[1]).toMatchObject({ integrationId: 7, planId: 7 });

        await wrapper.find("#field-integrationId").trigger("click");
        await flushPromises();
        await chooseOption(wrapper, 1);
        await flushPromises();

        expect(request.mock.calls.filter((call) => call[0] === "/external-products").at(-1)[1]).toMatchObject({ integrationId: 8, planId: null });
    });
});

describe("the headings of a screen", () => {
    // A reader walks a page by its headings, so a level skipped is a step that is not there.
    it("go down one level at a time", async () => {
        const router = createTestRouter("/tenants/1/edit");
        await router.isReady();

        useAuthStore().apply("abc", { id: 1, username: "root", timezone: "UTC" });
        vi.spyOn(api, "get").mockResolvedValue(TENANT);

        const wrapper = mountView(ResourceFormView, router);
        await flushPromises();

        const levels = [...wrapper.html().matchAll(/<h([1-6])\b/g)].map((found) => Number(found[1]));
        const jumps = levels.slice(1).filter((level, index) => level > levels[index] + 1);

        expect(levels.length).toBeGreaterThan(0);
        expect(jumps).toEqual([]);
    });
});

describe("ResourceFormView", () => {
    it("does not redirect after a pending save outlives its form", async () => {
        const router = createTestRouter("/tenants/new");
        await router.isReady();

        const response = Promise.withResolvers();
        vi.spyOn(api, "post").mockReturnValue(response.promise);
        const wrapper = mountView(ResourceFormView, router);
        await flushPromises();

        await wrapper.find("form").trigger("submit");
        wrapper.unmount();
        await router.push("/products/new");
        response.resolve({ id: 5 });
        await flushPromises();

        expect(router.currentRoute.value.path).toBe("/products/new");
    });

    it.each(["/tenants/new", "/credit-transactions/new"])("sends one write while the form at %s is pending", async (path) => {
        const router = createTestRouter(path);
        await router.isReady();

        const response = Promise.withResolvers();
        const create = vi.spyOn(api, "post").mockReturnValue(response.promise);
        const wrapper = mountView(ResourceFormView, router);
        await flushPromises();

        await wrapper.find("form").trigger("submit");
        await wrapper.find("form").trigger("submit");

        expect(create).toHaveBeenCalledTimes(1);

        response.resolve({ id: 5 });
        await flushPromises();
    });

    it.each([false, true])("keeps navigation intact when an earlier save settles with a refusal of %s", async (refused) => {
        const router = createTestRouter("/tenants/new");
        await router.isReady();

        const response = Promise.withResolvers();
        vi.spyOn(api, "post").mockReturnValue(response.promise);
        const wrapper = mountView(ResourceFormView, router);
        await flushPromises();

        await wrapper.find("form").trigger("submit");
        await router.push("/products/new");
        await flushPromises();

        if (refused) {
            response.reject({ message: "The earlier record was refused." });
        } else {
            response.resolve({ id: 5 });
        }

        await flushPromises();

        expect(router.currentRoute.value.path).toBe("/products/new");
        expect(wrapper.text()).not.toContain("The earlier record was refused.");
    });

    it("opens the view of a row the account may only read, because there is nothing it could save", async () => {
        const router = createTestRouter("/contents/4/edit");
        await router.isReady();

        usePermissionsStore().confined = true;
        vi.spyOn(api, "get").mockResolvedValue({ id: 4, title: "Everybody", tag: "all", tenantId: null });

        mountView(ResourceFormView, router);
        await flushPromises();

        expect(router.currentRoute.value.name).toBe("resource-detail");
        expect(router.currentRoute.value.params.id).toBe("4");
    });

    it("draws neither the form nor the save when the record it names did not load", async () => {
        // Moving from one record to another reuses the screen, and a form still holding the first would save it over the second.
        const router = createTestRouter("/tenants/1/edit");
        await router.isReady();

        const read = vi.spyOn(api, "get").mockResolvedValueOnce({ id: 1, name: "Acme", code: "acme", domain: "acme.example.org" }).mockRejectedValueOnce({ message: "This record is not here." });
        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();
        expect(wrapper.find("#field-name").element.value).toBe("Acme");

        await router.push("/tenants/2/edit");
        await flushPromises();

        expect(read).toHaveBeenCalledTimes(2);
        expect(wrapper.text()).toContain("This record is not here.");
        expect(wrapper.find("form").exists()).toBe(false);
        expect(wrapper.findAll("button").some((button) => button.text().includes("Save"))).toBe(false);
    });

    it("creates a record with the declared defaults", async () => {
        const router = createTestRouter("/tenants/new");
        await router.isReady();

        const create = vi.spyOn(api, "post").mockResolvedValue({ id: 5 });
        const push = vi.spyOn(router, "push");
        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();
        await wrapper.find("#field-name").setValue("Blue");
        await wrapper.find("#field-domain").setValue("blue.example.org");
        await wrapper.find("form").trigger("submit");
        await flushPromises();

        expect(create.mock.calls[0][1]).toMatchObject({ name: "Blue", domain: "blue.example.org", active: true, meta: {} });
        expect(push).toHaveBeenCalledWith({ name: "resource-list", params: { resource: "tenants" } });
    });

    it("waits to save while a field cannot be sent yet", async () => {
        // A metadata that is not JSON was dropped and the save reported success, so the edit was lost without a word.
        const router = createTestRouter("/tenants/new");
        await router.isReady();

        const wrapper = mountView(ResourceFormView, router);
        await flushPromises();

        const save = () => wrapper.find('button[form="resource-form"]');

        expect(save().attributes("disabled")).toBeUndefined();

        await wrapper.find("#field-meta").setValue("{broken");
        await wrapper.find("#field-meta").trigger("blur");

        expect(save().attributes("disabled")).toBeDefined();
    });

    it("keeps the record the address names when a slower answer arrives after it", async () => {
        // This screen is reused from one record to the next, and saving what an older answer filled in would write it over the record the address names.
        const router = createTestRouter("/tenants/1/edit");
        await router.isReady();

        useAuthStore().apply("abc", { id: 1, username: "root", timezone: "UTC" });

        let settleSlow;
        const slow = new Promise((resolve) => (settleSlow = resolve));

        vi.spyOn(api, "get")
            .mockImplementationOnce(() => slow)
            .mockResolvedValue({ ...TENANT, id: 2, name: "Blue" });

        const wrapper = mountView(ResourceFormView, router);

        await router.push("/tenants/2/edit");
        await flushPromises();

        settleSlow({ ...TENANT, id: 1, name: "Acme" });
        await flushPromises();

        expect(wrapper.find("#field-name").element.value).toBe("Blue");
    });

    it("shows the audit fields of the record it is editing, in the timezone of the account", async () => {
        const router = createTestRouter("/tenants/1/edit");
        await router.isReady();

        useAuthStore().apply("abc", { id: 1, username: "root", timezone: "UTC" });
        vi.spyOn(api, "get").mockResolvedValue(TENANT);

        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();

        expect(wrapper.find("#field-createdAt").text()).toContain("7/29/26");
        expect(wrapper.find("#field-createdAt").attributes("disabled")).toBeDefined();
    });

    it("opens a create screen with the defaults the api would apply", async () => {
        const router = createTestRouter("/content-categories/new");
        await router.isReady();

        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();

        expect(wrapper.find("[role=switch]").attributes("aria-checked")).toBe("true");
    });

    it("empties every level below the one that moved", async () => {
        const router = createTestRouter("/external-products/new");
        await router.isReady();

        vi.spyOn(api, "get").mockImplementation((path) => {
            if (path === "/plans/lookup/3") {
                return Promise.resolve({ id: 3, label: "Monthly" });
            }

            return Promise.resolve(path.startsWith("/integrations/lookup") ? { items: [{ id: 7, label: "acme - stripe" }] } : { items: [{ id: 3, label: "Monthly" }] });
        });

        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();
        await wrapper.find("#field-integrationId").trigger("click");
        await flushPromises();
        await chooseOption(wrapper, 0);
        await flushPromises();
        await wrapper.find("#field-planId").trigger("click");
        await flushPromises();
        await chooseOption(wrapper, 0);
        await flushPromises();

        expect(wrapper.find("#field-planId").text()).toContain("Monthly");

        await wrapper.find("#field-integrationId + button").trigger("click");
        await flushPromises();

        expect(wrapper.find("#field-planId").text()).toContain("Choose Integration first");
        expect(wrapper.find("#field-planId").attributes("disabled")).toBeDefined();
    });

    it("keeps the audit fields out of the create screen", async () => {
        const router = createTestRouter("/tenants/new");
        await router.isReady();

        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();

        expect(wrapper.find("#field-createdAt").exists()).toBe(false);
    });

    it("never sends a read only field back", async () => {
        const router = createTestRouter("/tenants/1/edit");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue(TENANT);

        const update = vi.spyOn(api, "put").mockResolvedValue({ id: 1 });
        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();
        await wrapper.find("form").trigger("submit");
        await flushPromises();

        expect(update.mock.calls[0][1]).not.toHaveProperty("createdAt");
        expect(update.mock.calls[0][1]).not.toHaveProperty("updatedAt");
    });

    it("loads a record for editing and updates it", async () => {
        const router = createTestRouter("/tenants/1/edit");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue(TENANT);

        const update = vi.spyOn(api, "put").mockResolvedValue({ id: 1 });
        const push = vi.spyOn(router, "push");
        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();

        expect(wrapper.find("#field-name").element.value).toBe("Acme");

        await wrapper.find("#field-name").setValue("Acme Books");
        await wrapper.find("form").trigger("submit");
        await flushPromises();

        expect(update.mock.calls[0][0]).toBe("/tenants/1");
        expect(update.mock.calls[0][1]).toMatchObject({ name: "Acme Books" });
        expect(push).toHaveBeenCalledWith({ name: "resource-list", params: { resource: "tenants" } });
    });

    it("leaves an untouched password out of the payload", async () => {
        const router = createTestRouter("/users/1/edit");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue({ id: 1, username: "root", email: "root@acme.com", role: "administrator", status: "active", gender: "none", timezone: "UTC", meta: {} });

        const update = vi.spyOn(api, "put").mockResolvedValue({ id: 1 });
        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();
        await wrapper.find("form").trigger("submit");
        await flushPromises();

        expect(update.mock.calls[0][1]).not.toHaveProperty("password");
    });

    it("asks for a password only of an account that is being created", async () => {
        vi.spyOn(api, "get").mockResolvedValue({ id: 1, username: "root", email: "root@acme.com", role: "administrator", status: "active", gender: "none", timezone: "UTC", meta: {} });

        const marked = async (path) => {
            const router = createTestRouter(path);
            await router.isReady();

            const wrapper = mountView(ResourceFormView, router);
            await flushPromises();

            return wrapper.find("label[for='field-password']").text().includes("*");
        };

        expect(await marked("/users/new")).toBe(true);
        expect(await marked("/users/1/edit")).toBe(false);
    });

    it("shows the field errors the api answered", async () => {
        const router = createTestRouter("/tenants/new");
        await router.isReady();

        vi.spyOn(api, "post").mockRejectedValue({ errors: { domain: "This domain is already in use." }, message: "" });

        const wrapper = mount(ResourceFormView, { global: { plugins: [router] }, attachTo: document.body });

        await flushPromises();
        await wrapper.find("form").trigger("submit");
        await flushPromises();

        // The refusal can sit far below where the save was pressed, so the keyboard is taken to it.
        expect(wrapper.text()).toContain("This domain is already in use.");
        expect(document.activeElement.id).toBe("field-domain");

        wrapper.unmount();
    });

    it("shows a failure that names no field", async () => {
        const router = createTestRouter("/tenants/new");
        await router.isReady();

        vi.spyOn(api, "post").mockRejectedValue({ errors: {}, message: "Something went wrong." });

        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();
        await wrapper.find("form").trigger("submit");
        await flushPromises();

        expect(wrapper.text()).toContain("Something went wrong.");
    });

    it("reports a record it could not load", async () => {
        const router = createTestRouter("/tenants/9/edit");
        await router.isReady();

        vi.spyOn(api, "get").mockRejectedValue({ message: "The requested record was not found." });

        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();

        expect(wrapper.text()).toContain("The requested record was not found.");
    });

    it("keeps editing a record it just created", async () => {
        const router = createTestRouter("/tenants/new");
        await router.isReady();

        vi.spyOn(api, "post").mockResolvedValue({ id: 5 });

        const push = vi.spyOn(router, "push");
        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();
        await wrapper
            .findAll("button")
            .find((button) => button.text().includes("continue"))
            .trigger("click");
        await flushPromises();

        expect(push).toHaveBeenCalledWith({ name: "resource-edit", params: { resource: "tenants", id: 5 } });
    });

    it("stays on the record it is editing and refreshes what the api derived", async () => {
        const router = createTestRouter("/tenants/1/edit");
        await router.isReady();

        const read = vi.spyOn(api, "get").mockResolvedValue(TENANT);
        vi.spyOn(api, "put").mockResolvedValue({ ...TENANT, name: "Acme Books" });

        const push = vi.spyOn(router, "push");
        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();
        await wrapper
            .findAll("button")
            .find((button) => button.text().includes("continue"))
            .trigger("click");
        await flushPromises();

        expect(push).not.toHaveBeenCalled();
        expect(read).toHaveBeenCalledTimes(2);
        expect(useUiStore().toasts.at(-1).tone).toBe("success");
    });

    it("offers to keep editing only where the record may be edited", async () => {
        const editable = createTestRouter("/tenants/new");
        await editable.isReady();

        const withEdit = mountView(ResourceFormView, editable);
        await flushPromises();

        expect(withEdit.findAll("button").some((button) => button.text().includes("continue"))).toBe(true);

        const ledger = createTestRouter("/credit-transactions/new");
        await ledger.isReady();

        const withoutEdit = mountView(ResourceFormView, ledger);
        await flushPromises();

        expect(withoutEdit.findAll("button").some((button) => button.text().includes("continue"))).toBe(false);
    });

    it("saves through the button in the bar, which names the form it stands outside of", async () => {
        const router = createTestRouter("/tenants/new");
        await router.isReady();

        const wrapper = mountView(ResourceFormView, router);
        await flushPromises();

        const form = wrapper.find("form");

        expect(form.attributes("id")).toBeTruthy();
        expect(wrapper.find('button[type="submit"]').attributes("form")).toBe(form.attributes("id"));
        expect(form.find('button[type="submit"]').exists()).toBe(false);
    });

    it("goes to the grid when the create is cancelled", async () => {
        const router = createTestRouter("/tenants/new");
        await router.isReady();

        const push = vi.spyOn(router, "push");
        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();
        await wrapper
            .findAll("button")
            .find((button) => button.text().includes("Cancel"))
            .trigger("click");

        expect(push).toHaveBeenCalledWith({ name: "resource-list", params: { resource: "tenants" } });
    });

    it("goes to the grid when the edit is cancelled, whatever screen led here", async () => {
        const router = createTestRouter("/tenants/1");
        await router.isReady();
        await router.push("/tenants/1/edit");

        vi.spyOn(api, "get").mockResolvedValue(TENANT);

        const push = vi.spyOn(router, "push");
        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();
        await wrapper
            .findAll("button")
            .find((button) => button.text().includes("Cancel"))
            .trigger("click");

        expect(push).toHaveBeenCalledWith({ name: "resource-list", params: { resource: "tenants" } });
    });
});

describe("ResourceDetailView", () => {
    it("offers no previous record actions after another detail cannot be read", async () => {
        const router = createTestRouter("/tenants/1");
        await router.isReady();
        vi.spyOn(api, "get").mockResolvedValueOnce(TENANT).mockRejectedValue({ message: "Record not found." });
        const wrapper = mountView(ResourceDetailView, router);
        await flushPromises();

        await router.push("/tenants/2");
        await flushPromises();

        expect(wrapper.text()).toContain("Record not found.");
        expect(wrapper.findAll("button").some((button) => button.text().includes("Edit"))).toBe(false);
        expect(wrapper.text()).not.toContain("Acme");
    });

    it("does not redirect after an old detail deletion answers on another record", async () => {
        const router = createTestRouter("/tenants/1");
        await router.isReady();
        vi.spyOn(api, "get").mockResolvedValue(TENANT);
        const pending = Promise.withResolvers();
        vi.spyOn(api, "remove").mockReturnValue(pending.promise);
        const wrapper = mountView(ResourceDetailView, router);
        await flushPromises();
        await wrapper
            .findAll("button")
            .find((button) => button.text().includes("Delete"))
            .trigger("click");
        await wrapper.findAll("footer button")[1].trigger("click");

        await router.push("/tenants/2");
        await flushPromises();
        pending.resolve(null);
        await flushPromises();

        expect(router.currentRoute.value.path).toBe("/tenants/2");
        expect(useUiStore().toasts).toHaveLength(0);
    });

    it("draws what a record of a resource nobody writes says, from the columns of its grid", async () => {
        const router = createTestRouter("/outbound-emails/7");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue({ id: 7, toAddress: "reader@acme.com", subject: "Confirm your address", template: "account-confirmation", status: "sent", tenant: null, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" });

        const wrapper = mountView(ResourceDetailView, router);
        await flushPromises();

        expect(wrapper.text()).toContain("reader@acme.com");
        expect(wrapper.text()).toContain("account-confirmation");
    });

    it("names the group a membership points at instead of breaking on it", async () => {
        const router = createTestRouter("/user-group-members/4");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue({ id: 4, groupId: 2, group: { id: 2, code: "finance", name: "Finance" }, userId: 9, user: { id: 9, displayName: "Reader" }, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" });

        const wrapper = mountView(ResourceDetailView, router);
        await flushPromises();

        expect(wrapper.text()).toContain("Finance");
        expect(wrapper.text()).toContain("Reader");
    });

    it("names the language of a row instead of drawing its id", async () => {
        const router = createTestRouter("/contents/3");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue({ id: 3, title: "Termos", tag: "terms", tenantId: 1, languageId: 2, language: { id: 2, name: "Portuguese" }, active: true, meta: {}, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" });

        const wrapper = mountView(ResourceDetailView, router);

        await flushPromises();

        expect(wrapper.text()).toContain("Portuguese");
    });

    it("draws a gateway's own name for a key as it is written, and never looks it up in a catalog", async () => {
        const warned = vi.spyOn(console, "warn").mockImplementation(() => {});
        const router = createTestRouter("/integrations/1");
        await router.isReady();

        useMetaStore().providerCredentials = { revenuecat: [{ field: "secret", label: "Secret API key (v1)", hint: "Project settings" }] };
        vi.spyOn(api, "get").mockResolvedValue({ id: 1, tenantId: 1, provider: "revenuecat", environment: "sandbox", webhookKey: "abc", hasSecret: true, active: true, meta: {}, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" });

        mountView(ResourceDetailView, router);
        await flushPromises();

        expect(warned.mock.calls.flat().join(" ")).not.toContain("Secret API key");
    });

    it("says a secret is kept under the field that never shows it", async () => {
        const router = createTestRouter("/integrations/1/edit");
        await router.isReady();

        const meta = useMetaStore();
        meta.providerCredentials = { revenuecat: [{ field: "revenuecat_api_key", label: "Secret API key (v1)", hint: "Project settings" }] };
        meta.enums = { provider: ["revenuecat"], environment: ["sandbox", "production"] };

        const record = { id: 1, tenantId: 1, provider: "revenuecat", environment: "sandbox", hasRevenuecatApiKey: true, active: true, meta: {}, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" };

        vi.spyOn(api, "get").mockImplementation((path) => Promise.resolve(path.includes("/lookup") ? { items: [] } : record));

        const wrapper = mountView(ResourceFormView, router);

        await flushPromises();

        expect(wrapper.text()).toContain("A value is already stored");
    });

    it("reads a gateway group as whether each key is kept", async () => {
        const router = createTestRouter("/integrations/1");
        await router.isReady();

        const meta = useMetaStore();
        meta.providerCredentials = { revenuecat: [{ field: "secret", label: "Secret API key (v1)", hint: "Project settings" }] };

        vi.spyOn(api, "get").mockResolvedValue({ id: 1, tenantId: 1, provider: "revenuecat", environment: "sandbox", webhookKey: "abc", hasRevenuecatApiKey: true, active: true, meta: {}, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" });

        const wrapper = mountView(ResourceDetailView, router);

        await flushPromises();

        expect(wrapper.text()).toContain("Secret API key (v1)");
    });

    it("reads a record and groups its fields", async () => {
        const router = createTestRouter("/tenants/1");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue(TENANT);

        const wrapper = mountView(ResourceDetailView, router);

        await flushPromises();

        expect(wrapper.text()).toContain("Acme");
        expect(wrapper.text()).toContain("Identification");
        expect(wrapper.text()).toContain("Audit");
    });

    it("shows the expanded relation of a lookup", async () => {
        const router = createTestRouter("/users/1");
        await router.isReady();
        usePermissionsStore().brands = true;

        vi.spyOn(api, "get").mockResolvedValue({ id: 1, username: "root", role: "administrator", status: "active", gender: "none", timezone: "UTC", meta: {}, tenantId: 1, tenant: { id: 1, code: "acme", name: "Acme" }, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" });

        const wrapper = mountView(ResourceDetailView, router);

        await flushPromises();

        expect(wrapper.text()).toContain("Acme");
    });

    it("shows no brand anywhere on an instance that serves one", async () => {
        const router = createTestRouter("/users/1");
        await router.isReady();
        usePermissionsStore().brands = false;

        vi.spyOn(api, "get").mockResolvedValue({ id: 1, username: "root", role: "administrator", status: "active", gender: "none", timezone: "UTC", meta: {}, tenantId: null, tenant: null, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" });

        const wrapper = mountView(ResourceDetailView, router);
        await flushPromises();

        expect(wrapper.text()).not.toContain("Tenant");
        expect(wrapper.text()).toContain("root");
    });

    it("shows no brand among the extra rows of a detail on an instance that serves one", async () => {
        const router = createTestRouter("/purchases/1");
        await router.isReady();
        usePermissionsStore().brands = false;

        vi.spyOn(api, "get").mockResolvedValue({ id: 1, reference: "ref-1", status: "paid", price: "10.000", currency: "USD", externalId: "pi_1", meta: {}, tenantId: null, tenant: null, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" });

        const wrapper = mountView(ResourceDetailView, router);
        await flushPromises();

        expect(wrapper.text()).not.toContain("Tenant");
        expect(wrapper.text()).toContain("pi_1");
    });

    it("shows the raw id when the relation is empty", async () => {
        const router = createTestRouter("/users/1");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue({ id: 1, username: "root", role: "administrator", status: "active", gender: "none", timezone: "UTC", meta: {}, tenantId: null, tenant: null, languageId: 4, language: null, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" });

        const wrapper = mountView(ResourceDetailView, router);

        await flushPromises();

        expect(wrapper.text()).toContain("4");
    });

    it("hides the password of a record", async () => {
        const router = createTestRouter("/users/1");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue({ id: 1, username: "root", role: "administrator", status: "active", gender: "none", timezone: "UTC", meta: {}, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" });

        const wrapper = mountView(ResourceDetailView, router);

        await flushPromises();

        expect(wrapper.text()).not.toContain("Password");
    });

    it("opens the edit screen and goes back to the list", async () => {
        const router = createTestRouter("/tenants/1");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue(TENANT);

        const push = vi.spyOn(router, "push");
        const wrapper = mountView(ResourceDetailView, router);

        await flushPromises();
        await wrapper
            .findAll("button")
            .find((button) => button.text().includes("Edit"))
            .trigger("click");
        await wrapper
            .findAll("button")
            .find((button) => button.text().includes("Back"))
            .trigger("click");

        expect(push).toHaveBeenCalledWith({ name: "resource-edit", params: { resource: "tenants", id: 1 } });
        expect(push).toHaveBeenCalledWith({ name: "resource-list", params: { resource: "tenants" } });
    });

    it("deletes after the confirmation", async () => {
        const router = createTestRouter("/tenants/1");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue(TENANT);

        const remove = vi.spyOn(api, "remove").mockResolvedValue(null);
        const push = vi.spyOn(router, "push");
        const wrapper = mountView(ResourceDetailView, router);

        await flushPromises();
        await wrapper
            .findAll("button")
            .find((button) => button.text().includes("Delete"))
            .trigger("click");
        await flushPromises();
        await wrapper.findAll("footer button")[1].trigger("click");
        await flushPromises();

        expect(remove).toHaveBeenCalledWith("/tenants/1");
        expect(push).toHaveBeenCalledWith({ name: "resource-list", params: { resource: "tenants" } });
    });

    it("reports a delete the api refused", async () => {
        const router = createTestRouter("/tenants/1");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue(TENANT);
        vi.spyOn(api, "remove").mockRejectedValue({ message: "This record is referenced by others." });

        const wrapper = mountView(ResourceDetailView, router);

        await flushPromises();
        await wrapper
            .findAll("button")
            .find((button) => button.text().includes("Delete"))
            .trigger("click");
        await wrapper.findAll("footer button")[1].trigger("click");
        await flushPromises();

        expect(useUiStore().toasts.at(-1).tone).toBe("error");
    });

    it("activates a subscription and reports what was delivered", async () => {
        const router = createTestRouter("/subscriptions/1");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue({ id: 1, tenantId: 1, userId: 1, planId: 1, status: "active", benefitStatus: "active", cancelAtPeriodEnd: false, meta: {}, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" });

        const activate = vi.spyOn(api, "post").mockResolvedValue({ granted: 2 });
        const wrapper = mountView(ResourceDetailView, router);

        await flushPromises();
        await wrapper
            .findAll("button")
            .find((button) => button.text().includes("Activate"))
            .trigger("click");
        await flushPromises();

        expect(activate).toHaveBeenCalledWith("/subscriptions/1/activate");
        expect(useUiStore().toasts.at(-1).message).toBe("2 deliveries were made.");
    });

    it("reports an activation the api refused", async () => {
        const router = createTestRouter("/subscriptions/1");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue({ id: 1, tenantId: 1, userId: 1, planId: 1, status: "active", benefitStatus: "active", cancelAtPeriodEnd: false, meta: {}, createdAt: "2026-07-29T12:00:00Z", updatedAt: "2026-07-29T12:00:00Z" });
        vi.spyOn(api, "post").mockRejectedValue({ message: "offline" });

        const wrapper = mountView(ResourceDetailView, router);

        await flushPromises();
        await wrapper
            .findAll("button")
            .find((button) => button.text().includes("Activate"))
            .trigger("click");
        await flushPromises();

        expect(useUiStore().toasts.at(-1).tone).toBe("error");
    });

    it("reports a record it could not read", async () => {
        const router = createTestRouter("/tenants/9");
        await router.isReady();

        vi.spyOn(api, "get").mockRejectedValue({ message: "The requested record was not found." });

        const wrapper = mountView(ResourceDetailView, router);

        await flushPromises();

        expect(wrapper.text()).toContain("The requested record was not found.");
    });

    it("hides the write actions of a read only resource", async () => {
        const router = createTestRouter("/benefit-grants/1");
        await router.isReady();

        vi.spyOn(api, "get").mockResolvedValue({
            id: 1,
            subscription_benefit_id: 1,
            grantKey: "1:activation",
            cycleKey: "activation",
            scheduledAt: "2026-07-29T12:00:00Z",
            status: "completed",
            requestedQuantity: 1,
            grantedQuantity: 1,
            result: {},
            attempts: 1,
            meta: {},
            createdAt: "2026-07-29T12:00:00Z",
            updatedAt: "2026-07-29T12:00:00Z",
        });

        const wrapper = mountView(ResourceDetailView, router);

        await flushPromises();

        expect(wrapper.findAll("button").some((button) => button.text().includes("Delete"))).toBe(false);
        expect(wrapper.findAll("button").some((button) => button.text().includes("Edit"))).toBe(false);
    });
});

describe("ProfileView", () => {
    const ACCOUNT = { hasPassword: true, token: "abc", username: "ada", email: "ada@acme.com", firstName: "Ada", lastName: "Lovelace", nickname: null, gender: "none", mobilePhone: null, timezone: "UTC", avatarUrl: null, displayName: "Ada Lovelace", languageId: null };

    beforeEach(() => {
        useAuthStore().apply("abc", { ...ACCOUNT, firstName: "Stale" });
        useMetaStore().enums = { user_gender: ["none", "female", "male"] };
    });

    it("is what the address answers, and not the resource the next route matches anything with", () => {
        expect(createTestRouter("/profile").resolve("/profile").name).toBe("profile");
    });

    it("fills itself from what the account answers now, and not from the snapshot sign in stored", async () => {
        vi.spyOn(api, "get").mockResolvedValue(ACCOUNT);

        const wrapper = mountView(ProfileView, createTestRouter("/profile"));

        await flushPromises();

        expect(api.get).toHaveBeenCalledWith("/account/me");
        expect(wrapper.find("#field-firstName").element.value).toBe("Ada");
    });

    it("writes the own account and hands the answer to what draws the name", async () => {
        vi.spyOn(api, "get").mockResolvedValue(ACCOUNT);

        const saved = vi.spyOn(api, "put").mockResolvedValue({ ...ACCOUNT, firstName: "Grace", displayName: "Grace Lovelace" });
        const wrapper = mountView(ProfileView, createTestRouter("/profile"));

        await flushPromises();
        await wrapper.find("#field-firstName").setValue("Grace");
        await wrapper.findAll("form")[0].trigger("submit");
        await flushPromises();

        expect(saved).toHaveBeenCalledWith("/account/me", expect.objectContaining({ firstName: "Grace", timezone: "UTC" }));
        expect(useAuthStore().user.displayName).toBe("Grace Lovelace");
    });

    it("points at the field the api refused", async () => {
        vi.spyOn(api, "get").mockResolvedValue(ACCOUNT);
        vi.spyOn(api, "put").mockRejectedValue({ message: "", errors: { email: "That address is already taken." } });

        const wrapper = mountView(ProfileView, createTestRouter("/profile"));

        await flushPromises();
        await wrapper.findAll("form")[0].trigger("submit");
        await flushPromises();

        expect(wrapper.text()).toContain("That address is already taken.");
    });

    it("takes the token the password change answered and leaves what the account reaches alone", async () => {
        const permissions = usePermissionsStore();
        permissions.reachable = ["tenants"];
        permissions.loaded = true;

        vi.spyOn(api, "get").mockResolvedValue(ACCOUNT);
        vi.spyOn(api, "post").mockResolvedValue({ token: "minted", user: ACCOUNT });

        const wrapper = mountView(ProfileView, createTestRouter("/profile"));

        await flushPromises();
        await wrapper.find("#field-currentPassword").setValue("s3cret-password");
        await wrapper.find("#field-newPassword").setValue("another-password");
        await wrapper.findAll("form")[1].trigger("submit");
        await flushPromises();

        expect(api.post).toHaveBeenCalledWith("/account/password", { currentPassword: "s3cret-password", newPassword: "another-password" });
        expect(useAuthStore().token).toBe("minted");

        // Signing out and back in is what empties this, and changing a password is neither.
        expect(permissions.loaded).toBe(true);
        expect(wrapper.find("#field-currentPassword").element.value).toBe("");
    });

    it("sends the picture to the one address that stores it and never holds a storage key", async () => {
        vi.spyOn(api, "get").mockResolvedValue(ACCOUNT);

        const sent = vi.spyOn(api, "post").mockResolvedValue({ ...ACCOUNT, avatarUrl: "/media/images/user/avatar/a.webp" });
        const wrapper = mountView(ProfileView, createTestRouter("/profile"));

        await flushPromises();

        const input = wrapper.find("#account-picture");
        Object.defineProperty(input.element, "files", { value: [new File(["x"], "face.png", { type: "image/png" })] });

        await input.trigger("change");
        await flushPromises();

        expect(sent.mock.calls[0][0]).toBe("/account/avatar");
        expect(sent.mock.calls[0][1]).toBeInstanceOf(FormData);
        expect(useAuthStore().user.avatarUrl).toBe("/media/images/user/avatar/a.webp");
    });
    it("holds every profile mutation while another profile write is pending", async () => {
        const response = Promise.withResolvers();
        vi.spyOn(api, "get").mockResolvedValue(ACCOUNT);
        vi.spyOn(api, "put").mockReturnValue(response.promise);

        const wrapper = mountView(ProfileView, createTestRouter("/profile"));
        await flushPromises();
        await wrapper.findAll("form")[0].trigger("submit");

        expect(wrapper.find("#account-picture").element.disabled).toBe(true);
        expect(wrapper.findAll('button[type="submit"]')[0].attributes("aria-busy")).toBe("true");
        expect(wrapper.findAll('button[type="submit"]')[0].element.disabled).toBe(false);
        expect(wrapper.findAll('button[type="submit"]')[1].element.disabled).toBe(true);

        response.resolve(ACCOUNT);
        await flushPromises();

        expect(wrapper.find("#account-picture").element.disabled).toBe(false);
        expect(wrapper.findAll('button[type="submit"]').every((button) => !button.element.disabled)).toBe(true);
    });

    it("does not overwrite another session with a pending profile save", async () => {
        const response = Promise.withResolvers();
        vi.spyOn(api, "get").mockResolvedValue(ACCOUNT);
        vi.spyOn(api, "put").mockReturnValue(response.promise);

        const wrapper = mountView(ProfileView, createTestRouter("/profile"));
        await flushPromises();
        await wrapper.findAll("form")[0].trigger("submit");

        useAuthStore().apply("another-session", { token: "another-account", firstName: "Current" });
        response.resolve({ ...ACCOUNT, firstName: "Earlier" });
        await flushPromises();

        expect(useAuthStore().user.firstName).toBe("Current");
    });

    it("does not restore a session when its password response arrives after signing out", async () => {
        const response = Promise.withResolvers();
        vi.spyOn(api, "get").mockResolvedValue(ACCOUNT);
        vi.spyOn(api, "post").mockReturnValue(response.promise);

        const wrapper = mountView(ProfileView, createTestRouter("/profile"));
        await flushPromises();
        await wrapper.findAll("form")[1].trigger("submit");

        useAuthStore().signOut();
        response.resolve({ token: "earlier-session", user: ACCOUNT });
        await flushPromises();

        expect(useAuthStore().isSignedIn).toBe(false);
        expect(useAuthStore().user).toBeNull();
    });

    it("does not restore account data when an avatar response arrives after signing out", async () => {
        const response = Promise.withResolvers();
        vi.spyOn(api, "get").mockResolvedValue(ACCOUNT);
        vi.spyOn(api, "post").mockReturnValue(response.promise);

        const wrapper = mountView(ProfileView, createTestRouter("/profile"));
        await flushPromises();

        const input = wrapper.find("#account-picture");
        Object.defineProperty(input.element, "files", { value: [new File(["x"], "face.png", { type: "image/png" })] });
        await input.trigger("change");

        useAuthStore().signOut();
        response.resolve({ ...ACCOUNT, avatarUrl: "/media/earlier.webp" });
        await flushPromises();

        expect(useAuthStore().user).toBeNull();
    });
});

describe("App", () => {
    it("hosts the routed view and the toasts", async () => {
        const router = createTestRouter();
        await router.isReady();

        const wrapper = mount(App, { global: { plugins: [router], stubs: { RouterView: true } } });

        expect(wrapper.html()).toContain("router-view");
    });
});
