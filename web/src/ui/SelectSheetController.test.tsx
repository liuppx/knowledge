import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { SelectSheetController } from "./SelectSheetController";

function SelectHarness() {
  const [value, setValue] = useState("first");
  return (
    <>
      <label>
        来源类型
        <select aria-label="来源类型" value={value} onChange={(event) => setValue(event.target.value)}>
          <option value="first">本地文件</option>
          <option value="second">Warehouse</option>
        </select>
      </label>
      <output>{value}</output>
      <SelectSheetController />
    </>
  );
}

describe("SelectSheetController", () => {
  it("opens an option list below its select and applies the chosen option", async () => {
    const user = userEvent.setup();
    render(<SelectHarness />);

    await user.click(screen.getByRole("combobox", { name: "来源类型" }));
    const menu = await screen.findByRole("listbox", { name: "来源类型" });
    const select = screen.getByRole("combobox", { name: "来源类型" });
    expect(menu).toHaveStyle({ top: `${select.getBoundingClientRect().bottom + 4}px` });
    await user.click(within(menu).getByRole("option", { name: "Warehouse" }));

    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "来源类型" })).toHaveValue("second");
    expect(screen.getByText("second")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "来源类型" })).toHaveAttribute("aria-expanded", "false");
    expect(menu).not.toBeInTheDocument();
  });

  it("moves through options with arrow keys and restores focus on escape", async () => {
    render(<SelectHarness />);
    const select = screen.getByRole("combobox", { name: "来源类型" });
    await userEvent.setup().click(select);

    const menu = await screen.findByRole("listbox", { name: "来源类型" });
    fireEvent.keyDown(document, { key: "ArrowDown" });
    const secondOption = within(menu).getByRole("option", { name: "Warehouse" });
    await waitFor(() => expect(secondOption).toHaveFocus());
    fireEvent.keyDown(document, { key: "Escape" });

    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(select).toHaveFocus();
  });

  it("closes when the user clicks outside the option list", async () => {
    const user = userEvent.setup();
    render(<SelectHarness />);
    await user.click(screen.getByRole("combobox", { name: "来源类型" }));
    expect(await screen.findByRole("listbox", { name: "来源类型" })).toBeInTheDocument();

    const select = screen.getByRole("combobox", { name: "来源类型" });
    expect(select).toHaveAttribute("aria-expanded", "true");
    await user.click(screen.getByText("first"));

    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(select).toHaveAttribute("aria-expanded", "false");
  });

  it("closes when the active select is clicked again", async () => {
    const user = userEvent.setup();
    render(<SelectHarness />);
    const select = screen.getByRole("combobox", { name: "来源类型" });
    await user.click(select);
    expect(await screen.findByRole("listbox", { name: "来源类型" })).toBeInTheDocument();

    await user.click(select);

    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(select).toHaveFocus();
    expect(select).toHaveAttribute("aria-expanded", "false");
  });
});
