function Table({ title, columns, rows, empty }) {
  return (
    <div className="table-wrap">
      <h3>{title}</h3>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c}>{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.length ? (
              rows.map((r) => (
                <tr key={r[0]}>
                  {r.map((cell, i) => (
                    <td key={i}>{cell}</td>
                  ))}
                </tr>
              ))
            ) : (
              <tr>
                <td className="empty" colSpan={columns.length}>
                  {empty}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function CanTables({ frames, signals }) {
  return (
    <div className="tables">
      <Table
        title="Raw frames"
        columns={["ID", "Message", "DLC", "Data", "Hz"]}
        rows={frames}
        empty="No frames yet. Press Start CAN."
      />
      <Table
        title="Decoded signals"
        columns={["Signal", "Value", "Unit", "Message"]}
        rows={signals}
        empty="Signals appear once frames match the DBC file."
      />
    </div>
  );
}
