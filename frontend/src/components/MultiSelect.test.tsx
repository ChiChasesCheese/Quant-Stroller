import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { MultiSelect } from "./MultiSelect";

test("renders each option as a checkbox and toggles via onChange", () => {
  function Harness() {
    const [selected, setSelected] = useState<string[]>(["mom"]);
    return (
      <MultiSelect
        label="因子"
        options={["mom", "value", "size"]}
        selected={selected}
        onChange={setSelected}
      />
    );
  }
  render(<Harness />);

  expect(screen.getByText("因子")).toBeInTheDocument();
  const mom = screen.getByRole("checkbox", { name: "mom" });
  const value = screen.getByRole("checkbox", { name: "value" });
  const size = screen.getByRole("checkbox", { name: "size" });
  expect(mom).toBeChecked();
  expect(value).not.toBeChecked();
  expect(size).not.toBeChecked();

  fireEvent.click(value);
  expect(value).toBeChecked();
  expect(mom).toBeChecked();

  fireEvent.click(mom);
  expect(mom).not.toBeChecked();
});
