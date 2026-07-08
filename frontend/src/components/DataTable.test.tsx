import { fireEvent, render, screen } from "@testing-library/react";
import { DataTable } from "./DataTable";

function dataRows() {
  return document.querySelectorAll("tbody tr");
}

function firstCellText() {
  const row = dataRows()[0];
  return row.querySelector("td")?.textContent;
}

test("renders column headers and row content", () => {
  render(
    <DataTable
      columns={["name", "score"]}
      rows={[
        ["alpha", 1],
        ["beta", 2],
      ]}
    />,
  );

  expect(screen.getByText("name")).toBeInTheDocument();
  expect(screen.getByText("score")).toBeInTheDocument();
  expect(screen.getByText("alpha")).toBeInTheDocument();
  expect(screen.getByText("beta")).toBeInTheDocument();
});

test("clicking a numeric header cycles asc -> desc, reordering rows", () => {
  render(
    <DataTable
      columns={["name", "score"]}
      rows={[
        ["a", 3],
        ["b", 1],
        ["c", 2],
      ]}
    />,
  );

  // default order = input order, unsorted
  expect(firstCellText()).toBe("a");

  const header = screen.getByText("score");

  // first click -> ascending
  fireEvent.click(header);
  expect(dataRows()[0].querySelectorAll("td")[1]?.textContent).toBe("1");
  expect(dataRows()[1].querySelectorAll("td")[1]?.textContent).toBe("2");
  expect(dataRows()[2].querySelectorAll("td")[1]?.textContent).toBe("3");

  // second click -> descending
  fireEvent.click(header);
  expect(dataRows()[0].querySelectorAll("td")[1]?.textContent).toBe("3");
  expect(dataRows()[1].querySelectorAll("td")[1]?.textContent).toBe("2");
  expect(dataRows()[2].querySelectorAll("td")[1]?.textContent).toBe("1");
});

test("sortable header exposes aria-sort reflecting the current sort state", () => {
  render(
    <DataTable
      columns={["name", "score"]}
      rows={[
        ["a", 3],
        ["b", 1],
      ]}
    />,
  );

  const header = screen.getByText("score").closest("th");
  expect(header).toHaveAttribute("aria-sort", "none");

  fireEvent.click(screen.getByText("score"));
  expect(header).toHaveAttribute("aria-sort", "ascending");

  fireEvent.click(screen.getByText("score"));
  expect(header).toHaveAttribute("aria-sort", "descending");
});

test("null cells sort last in both ascending and descending order, rendered as em dash", () => {
  render(
    <DataTable
      columns={["name", "score"]}
      rows={[
        ["a", 2],
        ["b", null],
        ["c", 1],
      ]}
    />,
  );

  const header = screen.getByText("score");

  fireEvent.click(header); // ascending
  expect(dataRows()[0].querySelectorAll("td")[1]?.textContent).toBe("1");
  expect(dataRows()[1].querySelectorAll("td")[1]?.textContent).toBe("2");
  expect(dataRows()[2].querySelectorAll("td")[1]?.textContent).toBe("—");

  fireEvent.click(header); // descending
  expect(dataRows()[0].querySelectorAll("td")[1]?.textContent).toBe("2");
  expect(dataRows()[1].querySelectorAll("td")[1]?.textContent).toBe("1");
  expect(dataRows()[2].querySelectorAll("td")[1]?.textContent).toBe("—");
});
